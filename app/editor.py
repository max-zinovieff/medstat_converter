"""Авторизация редактора наборов правил."""

import secrets
from hashlib import sha256

from flask import Blueprint, current_app, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash


bp = Blueprint("editor", __name__)


def credential_fingerprint():
    config = current_app.config
    user = config.get("EDITOR_USERNAME")
    password_hash = config.get("EDITOR_PASSWORD_HASH")
    if not (user and password_hash and current_app.secret_key):
        return None
    return sha256(f"{user}\0{password_hash}".encode()).hexdigest()


def can_edit():
    expected = credential_fingerprint()
    return expected is not None and secrets.compare_digest(session.get("editor", ""), expected)


def valid_csrf(token):
    expected = session.get("editor_csrf")
    return bool(expected and token and secrets.compare_digest(expected.encode(), token.encode()))


def may_write(token):
    return can_edit() and valid_csrf(token)


@bp.app_context_processor
def editor_context():
    return {
        "editor_configured": credential_fingerprint() is not None,
        "editor_signed_in": can_edit(),
        "editor_csrf": session.get("editor_csrf", ""),
    }


@bp.route("/editor/login", methods=["GET", "POST"])
def login():
    fingerprint = credential_fingerprint()
    if fingerprint is None:
        return redirect(url_for("converter.index"))
    if can_edit():
        return redirect(url_for("converter.index"))

    error = None
    status = 200
    if request.method == "POST":
        request.max_content_length = 8192
        if not valid_csrf(request.form.get("editor_csrf")):
            error, status = "Форма устарела. Попробуйте войти снова.", 403
        else:
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            correct_password = 0 < len(password) <= 256 and check_password_hash(
                current_app.config["EDITOR_PASSWORD_HASH"], password,
            )
            if correct_password and secrets.compare_digest(
                username.encode(), current_app.config["EDITOR_USERNAME"].encode(),
            ):
                session.clear()
                session.permanent = True
                session["editor"] = fingerprint
                session["editor_csrf"] = secrets.token_urlsafe(32)
                return redirect(url_for("converter.index"), code=303)
            error, status = "Неверный логин или пароль.", 401
    session.setdefault("editor_csrf", secrets.token_urlsafe(32))
    response = current_app.make_response((render_template("editor_login.html", error=error), status))
    response.cache_control.no_store = True
    return response


@bp.post("/editor/logout")
def logout():
    request.max_content_length = 8192
    if not may_write(request.form.get("editor_csrf")):
        return "Не удалось завершить сеанс.", 403
    session.clear()
    return redirect(url_for("converter.index"), code=303)
