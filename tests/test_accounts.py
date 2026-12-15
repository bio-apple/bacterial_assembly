"""Account management and auth helpers (unit + optional PostgreSQL integration)."""

import os
import re
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

os.environ.setdefault("ASSEMBLY_WEB_AUTOCREATE", "0")

from werkzeug.security import generate_password_hash

from web.accounts.account_validation import (
    MIN_PASSWORD_LENGTH,
    normalize_username,
    require_password_length,
    require_password_policy,
)
from web.accounts.viewer import (
    PLATFORM_ADMIN_INITIAL_PASSWORD,
    PLATFORM_ADMIN_USERNAME,
    ROLE_ADMIN,
    ROLE_LABELS,
    ROLE_USER,
    ROLES,
    is_admin as is_platform_admin,
    is_builtin_admin,
)


class PlatformAdminTests(unittest.TestCase):
    def test_only_admin_is_platform_admin(self):
        with mock.patch.dict(os.environ, {"ASSEMBLY_ADMIN_USERS": "ops,demo"}, clear=False):
            self.assertTrue(is_platform_admin(PLATFORM_ADMIN_USERNAME))
            self.assertFalse(is_platform_admin("ops"))
            self.assertFalse(is_platform_admin("demo"))
            self.assertFalse(is_platform_admin(None))
            self.assertFalse(is_platform_admin(""))


class RoleConceptTests(unittest.TestCase):
    def test_roles_and_labels(self):
        self.assertEqual(ROLES, (ROLE_USER, ROLE_ADMIN))
        self.assertEqual(ROLE_LABELS[ROLE_USER], "普通用户")
        self.assertEqual(ROLE_LABELS[ROLE_ADMIN], "管理员")

    def test_builtin_admin_is_fixed_username(self):
        self.assertTrue(is_builtin_admin(PLATFORM_ADMIN_USERNAME))
        self.assertFalse(is_builtin_admin("ops"))
        self.assertFalse(is_builtin_admin(None))

    def test_without_database_only_builtin_admin_is_admin(self):
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}, clear=False):
            self.assertFalse(is_platform_admin("ops"))
            self.assertTrue(is_platform_admin(PLATFORM_ADMIN_USERNAME))


class PasswordPolicyTests(unittest.TestCase):
    def test_password_length_minimum(self):
        with self.assertRaises(ValueError):
            require_password_length("short")
        require_password_length("a" * MIN_PASSWORD_LENGTH)

    def test_password_rejects_initial_and_username(self):
        with self.assertRaises(ValueError):
            require_password_policy(PLATFORM_ADMIN_INITIAL_PASSWORD)
        long_name = "u" * MIN_PASSWORD_LENGTH
        with self.assertRaises(ValueError):
            require_password_policy(long_name, username=long_name)
        require_password_policy("y" * MIN_PASSWORD_LENGTH + "!", username="lab_user")

    def test_normalize_username_rejects_invalid(self):
        with self.assertRaises(RuntimeError):
            normalize_username("bad name!")
        self.assertEqual(normalize_username("lab_user"), "lab_user")


PG_SUITE = bool(os.environ.get("DATABASE_URL", "").strip())

if PG_SUITE:
    _PROCESS_TEMP = tempfile.gettempdir()

    from web.app import create_app
    from web.migrate_pg import apply_migrations
    from web.infra.pg import connection
    from web.accounts.users_store import (
        account_role,
        create_account,
        ensure_platform_admin,
        fetch_user,
        set_account_disabled,
        set_account_password,
        upsert_users,
        user_must_change_password,
        verify_credentials,
    )

    def setUpModule():
        apply_migrations()

    class AccountsPgTests(unittest.TestCase):
        def setUp(self):
            self.user = "usr_" + uuid.uuid4().hex[:8]
            password = "x" * MIN_PASSWORD_LENGTH + "!"
            self.password = password
            self.tmp = tempfile.TemporaryDirectory(dir=_PROCESS_TEMP)
            self.root = Path(self.tmp.name)
            ensure_platform_admin()
            create_account(self.user, password)
            # Existing tests assume a usable session after create.
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE users SET must_change_password = false "
                        "WHERE username = %s",
                        (self.user,),
                    )
            self.app = create_app(
                {
                    "SECRET_KEY": "x" * 40,
                    "DATA_ROOT": str(self.root),
                    "USERS": {
                        self.user: generate_password_hash(password, method="scrypt"),
                    },
                }
            )
            self.client = self.app.test_client()

        def tearDown(self):
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM jobs WHERE owner = %s", (self.user,))
                    cur.execute("DELETE FROM notices WHERE owner = %s", (self.user,))
                    cur.execute("DELETE FROM uploads WHERE owner = %s", (self.user,))
                    cur.execute("DELETE FROM sequencing_batches WHERE owner = %s", (self.user,))
                    cur.execute("DELETE FROM samples WHERE owner = %s", (self.user,))
                    cur.execute("DELETE FROM users WHERE username = %s", (self.user,))
            self.tmp.cleanup()

        def login(self, username: str) -> None:
            with self.client.session_transaction() as sess:
                sess["username"] = username
                sess["csrf_token"] = "test-csrf"

        def _clear_must_change(self, username: str) -> None:
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE users SET must_change_password = false "
                        "WHERE username = %s",
                        (username,),
                    )

        def test_disabled_user_rejected_by_credential_check(self):
            set_account_disabled(self.user, True)
            self.assertFalse(verify_credentials(self.user, self.password))

        def test_non_admin_sees_password_link_not_provisioning(self):
            self.login(self.user)
            response = self.client.get("/admin/accounts")
            self.assertEqual(response.status_code, 200)
            body = response.get_data(as_text=True)
            self.assertIn("修改密码", body)
            self.assertIn("只对管理员开放", body)
            self.assertNotIn(">用户管理</span>", body)
            self.assertNotIn("创建用户", body)
            denied = self.client.post(
                "/admin/accounts/create",
                data={"csrf_token": "test-csrf", "username": "new-user", "password": self.password},
            )
            self.assertEqual(denied.status_code, 404)

        def test_admin_can_load_admin_page(self):
            self.login(PLATFORM_ADMIN_USERNAME)
            response = self.client.get("/admin/accounts")
            self.assertEqual(response.status_code, 200)
            body = response.get_data(as_text=True)
            self.assertIn("用户管理", body)
            self.assertIn("创建用户", body)

        def test_admin_can_create_user_and_cannot_be_disabled(self):
            created = "new_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, created)
            self.login(PLATFORM_ADMIN_USERNAME)
            created_response = self.client.post(
                "/admin/accounts/create",
                data={
                    "csrf_token": "test-csrf",
                    "username": created,
                    "password": self.password,
                },
            )
            self.assertEqual(created_response.status_code, 302)
            self.assertTrue(verify_credentials(created, self.password))
            self.assertTrue(user_must_change_password(created))
            short = self.client.post(
                "/admin/accounts/create",
                data={
                    "csrf_token": "test-csrf",
                    "username": created + "b",
                    "password": "123456",
                },
                follow_redirects=True,
            )
            self.assertEqual(short.status_code, 200)
            self.assertIn("至少需要 12 个字符", short.get_data(as_text=True))
            self.assertIsNone(fetch_user(created + "b"))
            denied = self.client.post(
                "/admin/accounts/set-disabled",
                data={
                    "csrf_token": "test-csrf",
                    "username": PLATFORM_ADMIN_USERNAME,
                    "disabled": "1",
                },
                follow_redirects=True,
            )
            self.assertEqual(denied.status_code, 200)
            self.assertIn("不能禁用内置管理员", denied.get_data(as_text=True))
            admin = fetch_user(PLATFORM_ADMIN_USERNAME)
            self.assertIsNotNone(admin)
            self.assertFalse(admin["disabled"])

        def _post_create(self, username: str, role: str | None):
            data = {
                "csrf_token": "test-csrf",
                "username": username,
                "password": self.password,
            }
            if role is not None:
                data["role"] = role
            return self.client.post(
                "/admin/accounts/create", data=data, follow_redirects=True
            )

        def test_admin_page_has_role_field_and_column(self):
            self.login(PLATFORM_ADMIN_USERNAME)
            body = self.client.get("/admin/accounts").get_data(as_text=True)
            self.assertIn('name="role"', body)
            self.assertIn("普通用户", body)
            self.assertIn("管理员", body)
            self.assertIn('data-label="角色"', body)

        def test_create_defaults_to_normal_user(self):
            created = "new_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, created)
            self.login(PLATFORM_ADMIN_USERNAME)
            response = self._post_create(created, None)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(fetch_user(created)["role"], ROLE_USER)
            self.assertFalse(is_platform_admin(created))
            self.assertIn("普通用户", response.get_data(as_text=True))

        def test_create_normal_user_and_admin_roles(self):
            normal = "new_" + uuid.uuid4().hex[:8]
            admin = "new_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, normal)
            self.addCleanup(self._delete_user, admin)
            self.login(PLATFORM_ADMIN_USERNAME)
            self._post_create(normal, ROLE_USER)
            self._post_create(admin, ROLE_ADMIN)
            self.assertEqual(account_role(normal), ROLE_USER)
            self.assertEqual(account_role(admin), ROLE_ADMIN)
            self.assertFalse(is_platform_admin(normal))
            self.assertTrue(is_platform_admin(admin))
            self.assertTrue(user_must_change_password(admin))

        def test_create_rejects_unknown_role(self):
            created = "new_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, created)
            self.login(PLATFORM_ADMIN_USERNAME)
            response = self._post_create(created, "superuser")
            self.assertIn("角色无效", response.get_data(as_text=True))
            self.assertIsNone(fetch_user(created))

        def test_non_admin_cannot_create_admin(self):
            created = "new_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, created)
            self.login(self.user)
            response = self.client.post(
                "/admin/accounts/create",
                data={
                    "csrf_token": "test-csrf",
                    "username": created,
                    "password": self.password,
                    "role": ROLE_ADMIN,
                },
            )
            self.assertEqual(response.status_code, 404)
            self.assertIsNone(fetch_user(created))

        def test_admin_role_account_gets_admin_features(self):
            admin = "new_" + uuid.uuid4().hex[:8]
            target = "new_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, admin)
            self.addCleanup(self._delete_user, target)
            create_account(admin, self.password, role=ROLE_ADMIN)
            self._clear_must_change(admin)
            self.login(admin)
            page = self.client.get("/admin/accounts").get_data(as_text=True)
            self.assertIn("创建用户", page)
            self._post_create(target, ROLE_USER)
            self.assertEqual(account_role(target), ROLE_USER)

        def test_disabled_admin_role_loses_admin_features(self):
            admin = "new_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, admin)
            create_account(admin, self.password, role=ROLE_ADMIN)
            self.assertTrue(is_platform_admin(admin))
            set_account_disabled(admin, True)
            self.assertFalse(is_platform_admin(admin))

        def test_admin_role_account_cannot_disable_or_delete_self_or_builtin(self):
            admin = "new_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, admin)
            create_account(admin, self.password, role=ROLE_ADMIN)
            self._clear_must_change(admin)
            self.login(admin)
            for path, field in (
                ("/admin/accounts/set-disabled", {"disabled": "1"}),
                ("/admin/accounts/delete", {}),
            ):
                response = self.client.post(
                    path,
                    data={"csrf_token": "test-csrf", "username": admin, **field},
                    follow_redirects=True,
                )
                self.assertIn("不能", response.get_data(as_text=True))
                self.assertIsNotNone(fetch_user(admin))
            builtin = self.client.post(
                "/admin/accounts/delete",
                data={"csrf_token": "test-csrf", "username": PLATFORM_ADMIN_USERNAME},
                follow_redirects=True,
            )
            self.assertIn("不能删除内置管理员", builtin.get_data(as_text=True))
            self.assertIsNotNone(fetch_user(PLATFORM_ADMIN_USERNAME))

        def test_builtin_admin_row_has_admin_role(self):
            ensure_platform_admin()
            self.assertEqual(fetch_user(PLATFORM_ADMIN_USERNAME)["role"], ROLE_ADMIN)

        def test_admin_role_sees_all_owners_in_history_scope(self):
            from web.accounts.viewer import viewer_for

            admin = "new_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, admin)
            create_account(admin, self.password, role=ROLE_ADMIN)
            self.assertEqual(viewer_for(admin).job_scope(), ("TRUE", []))
            self.assertEqual(
                viewer_for(self.user).job_scope(), ("owner = %s", [self.user])
            )

        def test_ensure_platform_admin_does_not_replace_password(self):
            ensure_platform_admin()
            original = fetch_user(PLATFORM_ADMIN_USERNAME)
            self.assertIsNotNone(original)
            replacement = generate_password_hash("z" * MIN_PASSWORD_LENGTH, method="scrypt")
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE users SET password_hash = %s WHERE username = %s",
                        (replacement, PLATFORM_ADMIN_USERNAME),
                    )
            try:
                ensure_platform_admin()
                current = fetch_user(PLATFORM_ADMIN_USERNAME)
                self.assertEqual(current["password_hash"], replacement)
                self.assertTrue(
                    verify_credentials(PLATFORM_ADMIN_USERNAME, "z" * MIN_PASSWORD_LENGTH)
                )
            finally:
                with connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE users SET password_hash = %s, disabled = %s, "
                            "must_change_password = %s WHERE username = %s",
                            (
                                original["password_hash"],
                                original["disabled"],
                                original["must_change_password"],
                                PLATFORM_ADMIN_USERNAME,
                            ),
                        )

        def test_create_and_reset_set_must_change_password(self):
            created = "mch_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, created)
            create_account(created, self.password)
            self.assertTrue(user_must_change_password(created))
            self._clear_must_change(created)
            self.assertFalse(user_must_change_password(created))
            set_account_password(created, self.password + "a", must_change=True)
            self.assertTrue(user_must_change_password(created))
            set_account_password(created, self.password + "b", must_change=False)
            self.assertFalse(user_must_change_password(created))

        def test_must_change_gate_html_and_api(self):
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE users SET must_change_password = true "
                        "WHERE username = %s",
                        (self.user,),
                    )
            self.login(self.user)
            blocked = self.client.get("/overview", follow_redirects=False)
            self.assertIn(blocked.status_code, {302, 303})
            self.assertIn("/account/password", blocked.headers.get("Location", ""))
            api = self.client.get("/api/host")
            self.assertEqual(api.status_code, 403)
            self.assertEqual(api.get_json().get("code"), "must_change_password")
            allowed = self.client.get("/account/password")
            self.assertEqual(allowed.status_code, 200)
            self.assertIn("须修改密码", allowed.get_data(as_text=True))
            self.assertNotIn('name="old_password"', allowed.get_data(as_text=True))

        def test_must_change_password_change_skips_old_and_clears_flag(self):
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE users SET must_change_password = true "
                        "WHERE username = %s",
                        (self.user,),
                    )
            self.login(self.user)
            new_password = "n" * MIN_PASSWORD_LENGTH + "!"
            response = self.client.post(
                "/account/password",
                data={
                    "csrf_token": "test-csrf",
                    "new_password": new_password,
                    "confirm_password": new_password,
                },
                follow_redirects=False,
            )
            self.assertIn(response.status_code, {302, 303})
            self.assertIn("/overview", response.headers.get("Location", ""))
            self.assertFalse(user_must_change_password(self.user))
            self.assertTrue(verify_credentials(self.user, new_password))
            self.password = new_password

        def test_upsert_users_leaves_must_change_false(self):
            imported = "imp_" + uuid.uuid4().hex[:8]
            self.addCleanup(self._delete_user, imported)
            password_hash = generate_password_hash(self.password, method="scrypt")
            upsert_users({imported: password_hash})
            row = fetch_user(imported)
            self.assertIsNotNone(row)
            self.assertFalse(row["must_change_password"])

        def test_ensure_platform_admin_create_sets_must_change(self):
            original = fetch_user(PLATFORM_ADMIN_USERNAME)
            self.assertIsNotNone(original)
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM users WHERE username = %s",
                        (PLATFORM_ADMIN_USERNAME,),
                    )
            try:
                ensure_platform_admin()
                row = fetch_user(PLATFORM_ADMIN_USERNAME)
                self.assertIsNotNone(row)
                self.assertTrue(row["must_change_password"])
                self.assertTrue(
                    verify_credentials(
                        PLATFORM_ADMIN_USERNAME, PLATFORM_ADMIN_INITIAL_PASSWORD
                    )
                )
            finally:
                with connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "DELETE FROM users WHERE username = %s",
                            (PLATFORM_ADMIN_USERNAME,),
                        )
                        cur.execute(
                            """
                            INSERT INTO users (
                                username, password_hash, disabled, must_change_password
                            ) VALUES (%s, %s, %s, %s)
                            """,
                            (
                                original["username"],
                                original["password_hash"],
                                original["disabled"],
                                original["must_change_password"],
                            ),
                        )

        def _delete_user(self, username: str) -> None:
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM users WHERE username = %s", (username,))

        def test_delete_removes_owned_rows_and_files(self):
            from web.accounts.account_delete import delete_account
            from web.intake.analysis_task_intake import insert_new_job_catalog

            job_id = str(uuid.uuid4())
            job_dir = self.root / "jobs" / job_id
            (job_dir / "output").mkdir(parents=True)
            (job_dir / "output" / "contigs.fa").write_text(">c\nA\n", encoding="utf-8")
            upload_id = str(uuid.uuid4())
            upload_dir = self.root / "uploads" / "chunks" / upload_id
            upload_dir.mkdir(parents=True)
            (upload_dir / "part").write_text("reads", encoding="utf-8")
            other = self.root / "jobs" / "other-account"
            other.mkdir()
            (other / "keep.txt").write_text("stay", encoding="utf-8")
            with connection() as db:
                insert_new_job_catalog(
                    db,
                    owner=self.user,
                    sample=self.user,
                    job_id=job_id,
                    assembler_list=["spades"],
                    threads=1,
                    kmers_text=None,
                    spades_careful=False,
                    input_paths=(job_dir / "input" / "R1.fastq.gz", job_dir / "input" / "R2.fastq.gz"),
                    output_dir=job_dir / "output",
                    log_path=job_dir / "logs" / "job.log",
                    original_names=("a_R1.fastq.gz", "a_R2.fastq.gz"),
                    original_sha=(None, None),
                    claimed=None,
                )
                with db.cursor() as cur:
                    cur.execute(
                        "UPDATE jobs SET status = 'succeeded' WHERE id = %s",
                        (job_id,),
                    )
                    cur.execute(
                        """
                        INSERT INTO uploads (
                            id, owner, role, filename, size, chunk_size, chunk_count, status
                        ) VALUES (%s, %s, 'r1', 'a_R1.fastq.gz', 1, 1, 1, 'pending')
                        """,
                        (upload_id, self.user),
                    )
            delete_account(self.user, self.root)
            self.assertIsNone(fetch_user(self.user))
            self.assertFalse(job_dir.exists())
            self.assertFalse(upload_dir.exists())
            self.assertTrue((other / "keep.txt").is_file())
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT COUNT(*) AS n FROM samples WHERE owner = %s", (self.user,))
                    self.assertEqual(cur.fetchone()["n"], 0)
                    cur.execute("SELECT COUNT(*) AS n FROM notices WHERE owner = %s", (self.user,))
                    self.assertEqual(cur.fetchone()["n"], 0)

        def test_delete_stops_when_a_task_cannot_be_stopped(self):
            from web.accounts.account_delete import AccountDeleteBlocked, delete_account
            from web.intake.analysis_task_intake import insert_new_job_catalog
            from web.tasks.task_cancel import CancelOutcome

            job_id = str(uuid.uuid4())
            job_dir = self.root / "jobs" / job_id
            (job_dir / "output").mkdir(parents=True)
            with connection() as db:
                insert_new_job_catalog(
                    db,
                    owner=self.user,
                    sample=self.user,
                    job_id=job_id,
                    assembler_list=["spades"],
                    threads=1,
                    kmers_text=None,
                    spades_careful=False,
                    input_paths=(job_dir / "R1.fastq.gz", job_dir / "R2.fastq.gz"),
                    output_dir=job_dir / "output",
                    log_path=job_dir / "job.log",
                    original_names=("a_R1.fastq.gz", "a_R2.fastq.gz"),
                    original_sha=(None, None),
                    claimed=None,
                )
            blocked = CancelOutcome("cancelling", "queued", True, False, "still running")
            with mock.patch("web.tasks.task_cancel.request_cancel", return_value=blocked):
                with self.assertRaises(AccountDeleteBlocked):
                    delete_account(self.user, self.root)
            self.assertIsNotNone(fetch_user(self.user))
            self.assertTrue(job_dir.exists())
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT id FROM jobs WHERE id = %s", (job_id,))
                    self.assertIsNotNone(cur.fetchone())

        def test_only_admin_can_delete_accounts(self):
            self.login(self.user)
            denied = self.client.post(
                "/admin/accounts/delete",
                data={"csrf_token": "test-csrf", "username": self.user},
            )
            self.assertEqual(denied.status_code, 404)
            self.assertIsNotNone(fetch_user(self.user))
            self.login(PLATFORM_ADMIN_USERNAME)
            page = self.client.get("/admin/accounts")
            self.assertEqual(page.status_code, 200)
            body = page.get_data(as_text=True)
            self.assertIn("删除账号", body)
            delete_targets = re.findall(
                r'action="/admin/accounts/delete"[^>]*>.*?'
                r'name="username" value="([^"]+)"',
                body,
                flags=re.S,
            )
            self.assertNotIn(PLATFORM_ADMIN_USERNAME, delete_targets)
            kept = self.client.post(
                "/admin/accounts/delete",
                data={"csrf_token": "test-csrf", "username": PLATFORM_ADMIN_USERNAME},
                follow_redirects=True,
            )
            self.assertIn("不能删除内置管理员", kept.get_data(as_text=True))
            self.assertIsNotNone(fetch_user(PLATFORM_ADMIN_USERNAME))
            removed = self.client.post(
                "/admin/accounts/delete",
                data={"csrf_token": "test-csrf", "username": self.user},
                follow_redirects=True,
            )
            self.assertIn(f"已删除账号 {self.user}", removed.get_data(as_text=True))
            self.assertIsNone(fetch_user(self.user))

        def test_disabled_session_cleared_on_next_request(self):
            self.login(self.user)
            set_account_disabled(self.user, True)
            response = self.client.get("/overview", follow_redirects=False)
            self.assertIn(response.status_code, {302, 303})
            self.assertIn("/login", response.headers.get("Location", ""))

else:

    class AccountsPgTests(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            raise unittest.SkipTest("DATABASE_URL is not set; PostgreSQL account tests skipped")


if __name__ == "__main__":
    unittest.main()