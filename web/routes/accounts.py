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
from web.platform_admin import PLATFORM_ADMIN_USERNAME, is_platform_admin
from web.service_restart import (
    ServiceRestartError,
    has_active_jobs,
    request_service_restart,
)
from web.account_validation import MIN_PASSWORD_LENGTH, normalize_username, require_password_length
from web.users_store import (
    create_account,
    list_user_accounts,
    set_account_disabled,
    set_account_password,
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

    @bp.get("/account/password")
    @login_required
    def change_password():
        return render_template(
            "change_password.html",
            username=session["username"],
            csrf_token=csrf_token(),
            error=None,
            min_length=MIN_PASSWORD_LENGTH,
        )

    @bp.post("/account/password")
    @login_required
    def change_password_post():
        require_csrf()
        old_password = request.form.get("old_password", "")
        new_password = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        username = session["username"]
        if not verify_credentials(username, old_password):
            return (
                render_template(
                    "change_password.html",
                    username=username,
                    csrf_token=csrf_token(),
                    error="当前密码不正确。",
                    min_length=MIN_PASSWORD_LENGTH,
                ),
                400,
            )
        if new_password != confirm:
            return (
                render_template(
                    "change_password.html",
                    username=username,
                    csrf_token=csrf_token(),
                    error="两次输入的新密码不一致。",
                    min_length=MIN_PASSWORD_LENGTH,
                ),
                400,
            )
        try:
            require_password_length(new_password)
            set_account_password(username, new_password)
        except ValueError as error:
            return (
                render_template(
                    "change_password.html",
                    username=username,
                    csrf_token=csrf_token(),
                    error=str(error),
                    min_length=MIN_PASSWORD_LENGTH,
                ),
                400,
            )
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
            min_length=MIN_PASSWORD_LENGTH,
            messages=[],
        )

    @bp.post("/admin/accounts/create")
    @platform_admin_required
    def admin_create_account():
        require_csrf()
        username_raw = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        try:
            normalize_username(username_raw)
            require_password_length(password)
            create_account(username_raw, password)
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
        flash(f"已开通账号 {username_raw}。")
        return redirect(url_for("admin_accounts"))

    @bp.post("/admin/accounts/reset-password")
    @platform_admin_required
    def admin_reset_password():
        require_csrf()
        target = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        try:
            require_password_length(password)
            set_account_password(target, password)
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("admin_accounts"))
        except LookupError:
            flash("账号不存在。")
            return redirect(url_for("admin_accounts"))
        except RuntimeError:
            flash("账号名无效。")
            return redirect(url_for("admin_accounts"))
        flash(f"已重置 {target} 的密码。")
        return redirect(url_for("admin_accounts"))

    @bp.post("/admin/accounts/set-disabled")
    @platform_admin_required
    def admin_set_disabled():
        require_csrf()
        target = request.form.get("username", "").strip()
        disabled_raw = request.form.get("disabled", "").strip().lower()
        disabled = disabled_raw in {"1", "true", "yes", "on"}
        actor = session["username"]
        if disabled and target == PLATFORM_ADMIN_USERNAME:
            flash("不能禁用平台管理员。")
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
        if target == PLATFORM_ADMIN_USERNAME:
            flash("不能删除平台管理员。")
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
        flash("已恢复出厂设置：用户账号、样本、上传、任务记录及分析文件已清除；平台管理员账号和部署配置已保留。")
        return redirect(url_for("device_info"))

    @bp.post("/admin/services/restart", endpoint="restart_application_services")
    @platform_admin_required
    def restart_application_services():
        require_csrf()
        try:
            if has_active_jobs(connection):
                current_app.logger.warning(
                    "Application service restart blocked because active jobs exist"
                )
                flash("当前存在排队中、分析中或取消中的任务，服务未重启。")
                return redirect(url_for("device_info"))
        except (DatabaseError, RuntimeError):
            current_app.logger.exception(
                "Could not check active jobs before service restart"
            )
            flash("无法确认活动任务状态，未执行服务重启。")
            return redirect(url_for("device_info"))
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
        flash("已提交重启请求：Web 与两个 Worker 服务将重新启动。")
        return redirect(url_for("device_info"))