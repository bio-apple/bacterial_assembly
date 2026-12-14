"""Account self-service and platform-admin management routes."""

from __future__ import annotations

from functools import wraps
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from web.account_delete import AccountDeleteBlocked, delete_account
from web.factory_reset import FactoryResetBlocked, reset_user_data
from web.pg import DatabaseError, IntegrityError, UniqueViolation
from web.platform_admin import (
    PLATFORM_ADMIN_USERNAME,
    ROLE_LABELS,
    ROLE_USER,
    ROLES,
    is_builtin_admin,
    is_platform_admin,
)
from web.service_restart import (
    ServiceRestartError,
    request_service_restart,
)
from web.account_validation import (
    MIN_PASSWORD_LENGTH,
    normalize_username,
    require_password_policy,
)
from web.users_store import (
    create_account,
    list_user_accounts,
    set_account_disabled,
    set_account_password,
    user_must_change_password,
    verify_credentials,
)


def register_routes(bp: Blueprint, hooks) -> None:
    login_required = hooks.login_required
    require_csrf = hooks.require_csrf
    csrf_token = hooks.csrf_token
    connection = hooks.connection

    def platform_admin_required(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if not is_platform_admin(session.get("username")):
                abort(404)
            return view(*args, **kwargs)

        return wrapped

    def _change_password_page(*, error: str | None = None, status: int = 200):
        username = session["username"]
        must_change = user_must_change_password(username)
        return (
            render_template(
                "change_password.html",
                username=username,
                csrf_token=csrf_token(),
                error=error,
                min_length=MIN_PASSWORD_LENGTH,
                must_change_password=must_change,
                require_old_password=not must_change,
            ),
            status,
        )

    @bp.get("/account/password")
    @login_required
    def change_password():
        body, _status = _change_password_page()
        return body

    @bp.post("/account/password")
    @login_required
    def change_password_post():
        require_csrf()
        old_password = request.form.get("old_password", "")
        new_password = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        username = session["username"]
        must_change = user_must_change_password(username)
        if not must_change and not verify_credentials(username, old_password):
            body, status = _change_password_page(
                error="当前密码不正确。", status=400
            )
            return body, status
        if new_password != confirm:
            body, status = _change_password_page(
                error="两次输入的新密码不一致。", status=400
            )
            return body, status
        try:
            require_password_policy(new_password, username=username)
            set_account_password(username, new_password, must_change=False)
        except ValueError as error:
            body, status = _change_password_page(error=str(error), status=400)
            return body, status
        flash("密码已更新，下次登录请使用新密码。")
        return redirect(url_for("overview"))

    @bp.get("/admin/accounts")
    @login_required
    def admin_accounts():
        admin = is_platform_admin(session.get("username"))
        return render_template(
            "admin_accounts.html",
            username=session["username"],
            csrf_token=csrf_token(),
            accounts=list_user_accounts() if admin else [],
            manage_accounts=admin,
            platform_admin=PLATFORM_ADMIN_USERNAME,
            roles=ROLES,
            role_labels=ROLE_LABELS,
            default_role=ROLE_USER,
            min_length=MIN_PASSWORD_LENGTH,
            messages=[],
        )

    @bp.post("/admin/accounts/create")
    @platform_admin_required
    def admin_create_account():
        require_csrf()
        username_raw = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", ROLE_USER).strip() or ROLE_USER
        try:
            normalize_username(username_raw)
            require_password_policy(password, username=username_raw)
            create_account(username_raw, password, role=role)
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("admin_accounts"))
        except UniqueViolation:
            flash("该账号已存在。")
            return redirect(url_for("admin_accounts"))
        except IntegrityError:
            flash("开通账号失败，请稍后重试。")
            return redirect(url_for("admin_accounts"))
        except RuntimeError:
            flash("账号名格式无效。")
            return redirect(url_for("admin_accounts"))
        flash(f"已开通账号 {username_raw}（{ROLE_LABELS[role]}）。")
        return redirect(url_for("admin_accounts"))

    @bp.post("/admin/accounts/reset-password")
    @platform_admin_required
    def admin_reset_password():
        require_csrf()
        target = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        try:
            require_password_policy(password, username=target)
            set_account_password(target, password, must_change=True)
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("admin_accounts"))
        except LookupError:
            flash("账号不存在。")
            return redirect(url_for("admin_accounts"))
        except RuntimeError:
            flash("账号名无效。")
            return redirect(url_for("admin_accounts"))
        flash(f"已重置 {target} 的密码；对方下次登录须修改密码。")
        return redirect(url_for("admin_accounts"))

    @bp.post("/admin/accounts/set-disabled")
    @platform_admin_required
    def admin_set_disabled():
        require_csrf()
        target = request.form.get("username", "").strip()
        disabled_raw = request.form.get("disabled", "").strip().lower()
        disabled = disabled_raw in {"1", "true", "yes", "on"}
        actor = session["username"]
        if disabled and is_builtin_admin(target):
            flash("不能禁用内置管理员 admin。")
            return redirect(url_for("admin_accounts"))
        if target == actor and disabled:
            flash("不能禁用当前登录账号。")
            return redirect(url_for("admin_accounts"))
        try:
            set_account_disabled(target, disabled)
        except LookupError:
            flash("账号不存在。")
            return redirect(url_for("admin_accounts"))
        except RuntimeError:
            flash("账号名无效。")
            return redirect(url_for("admin_accounts"))
        if disabled:
            flash(f"已禁用账号 {target}。")
        else:
            flash(f"已重新启用账号 {target}。")
        return redirect(url_for("admin_accounts"))

    @bp.post("/admin/accounts/delete")
    @platform_admin_required
    def admin_delete_account():
        require_csrf()
        target = request.form.get("username", "").strip()
        if is_builtin_admin(target):
            flash("不能删除内置管理员 admin。")
            return redirect(url_for("admin_accounts"))
        if target == session["username"]:
            flash("不能删除当前登录账号。")
            return redirect(url_for("admin_accounts"))
        try:
            delete_account(target, Path(current_app.config["DATA_ROOT"]))
        except LookupError:
            flash("账号不存在。")
            return redirect(url_for("admin_accounts"))
        except AccountDeleteBlocked:
            flash("分析容器没有停下来，账号没有删除。")
            return redirect(url_for("admin_accounts"))
        except RuntimeError:
            flash("账号名无效。")
            return redirect(url_for("admin_accounts"))
        flash(f"已删除账号 {target} 及其数据。")
        return redirect(url_for("admin_accounts"))

    @bp.post("/admin/factory-reset", endpoint="factory_reset")
    @platform_admin_required
    def factory_reset():
        require_csrf()
        if request.form.get("confirmation") != "恢复出厂设置":
            flash("确认文字不匹配，未执行恢复出厂设置。")
            return redirect(url_for("device_info"))
        try:
            reset_user_data(Path(current_app.config["DATA_ROOT"]))
        except FactoryResetBlocked:
            flash("有分析任务尚未停止，未删除数据。请确认任务停止后重试。")
            return redirect(url_for("device_info"))
        except DatabaseError:
            current_app.logger.exception("Factory reset database transaction failed")
            flash("恢复出厂设置未能完成；部分文件可能已清除，请核对数据目录后重试。")
            return redirect(url_for("device_info"))
        except OSError:
            current_app.logger.exception(
                "Factory reset storage cleanup failed for admin"
            )
            flash("恢复出厂设置未能完成；部分文件可能已清除，请联系管理员检查数据目录。")
            return redirect(url_for("device_info"))
        current_app.logger.warning("Factory reset requested by platform admin")
        flash("已恢复出厂设置：用户账号、样本、上传、任务记录及分析文件已清除；内置管理员 admin 和部署配置已保留，其他管理员账号已一并清除。")
        return redirect(url_for("device_info"))

    @bp.post("/admin/services/restart", endpoint="restart_application_services")
    @platform_admin_required
    def restart_application_services():
        require_csrf()
        try:
            request_service_restart()
        except ServiceRestartError:
            current_app.logger.exception(
                "Application service restart request failed"
            )
            flash("服务重启请求未能提交，请联系系统维护者检查服务授权。")
            return redirect(url_for("device_info"))
        current_app.logger.warning(
            "Application service restart scheduled by platform admin"
        )
        flash(
            "已提交重启请求：Web 与两个 Worker 将重新启动；"
            "活动分析任务会在启动后按断点续跑恢复。"
        )
        return redirect(url_for("device_info"))