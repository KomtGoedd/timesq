"""After-sales routes of the Time Square app.

care     dashboard and notifications                     (US-04, US-06, US-07)
devices  register devices, details, Health Score, trade-in (US-01..03, US-05, US-29..31)
support  report a problem, track it, chatbot, contact, FAQ (US-12..16, US-35)
         knowledge library: manuals, tutorials, videos, search (US-08, US-09)
account  privacy settings, data export, delete account      (US-24)
         two-factor authentication settings                (US-23)
admin    service desk: tickets and contact requests          (US-33)
"""
import json
import secrets
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_login import current_user, login_required, logout_user
from sqlalchemy import func, select
from wtforms.fields.choices import SelectChoice

from . import aftersales, knowledge, security
from .extensions import db
from .forms import (
    ConfirmPasswordForm,
    ContactForm,
    DeleteAccountForm,
    MessageForm,
    ReportForm,
    SerialForm,
    TicketStatusForm,
    TwoFactorForm,
)
from .models import (
    CONSENT_PURPOSES,
    PROBLEM_CATEGORIES,
    REGISTRATION_METHODS,
    ArticleFeedback,
    Attachment,
    Consent,
    ContactRequest,
    Device,
    Notification,
    SelfServiceEvent,
    SupportTicket,
    TicketUpdate,
)
from .routes import admin_bp

care_bp = Blueprint("care", __name__)
devices_bp = Blueprint("devices", __name__, url_prefix="/apparaten")
support_bp = Blueprint("support", __name__, url_prefix="/hulp")
privacy_bp = Blueprint("privacy", __name__, url_prefix="/account")


def register_care_blueprints(app) -> None:
    for blueprint in (care_bp, devices_bp, support_bp, privacy_bp):
        app.register_blueprint(blueprint)


# Every after-sales page belongs to a logged-in customer.
for _bp in (care_bp, devices_bp, support_bp, privacy_bp):
    _bp.before_request(login_required(lambda: None))


def _now():
    return datetime.now(timezone.utc)


def _own_device_or_404(device_id: int) -> Device:
    device = db.session.get(Device, device_id)
    if device is None or device.owner_id != current_user.id:
        abort(404)
    return device


def _own_ticket_or_404(ticket_id: int) -> SupportTicket:
    ticket = db.session.get(SupportTicket, ticket_id)
    if ticket is None or ticket.user_id != current_user.id:
        abort(404)
    return ticket


def _device_link(device: Device) -> str:
    return url_for("devices.detail", device_id=device.id)


# =========================================================================== #
# Dashboard and notifications (US-04, US-06, US-07)
# =========================================================================== #
def dashboard_view():
    aftersales.refresh_device_notifications(current_user, _device_link)
    db.session.commit()
    devices = [(d, aftersales.health_score(d), aftersales.battery_prediction(d)) for d in current_user.devices]
    return render_template(
        "care/dashboard.html",
        devices=devices,
        open_tickets=[t for t in current_user.tickets if t.is_open],
        recommendations=aftersales.recommendations(current_user),
        personalisation=current_user.has_consent("personalisatie"),
        software_up_to_date=aftersales.software_up_to_date,
        impact=aftersales.impact_for(current_user),
    )


@care_bp.route("/dashboard")
def dashboard():
    return dashboard_view()


@care_bp.route("/meldingen")
def notifications():
    items = list(current_user.notifications)
    unread_ids = {n.id for n in items if not n.read}
    for notification in items:
        notification.read = True
    db.session.commit()
    return render_template("care/notifications.html", notifications=items, unread_ids=unread_ids)


# =========================================================================== #
# Devices (US-01..03 register, US-05 details)
# =========================================================================== #
@devices_bp.route("/")
def index():
    devices = [(d, aftersales.health_score(d)) for d in current_user.devices]
    return render_template("devices/index.html", devices=devices)


@devices_bp.route("/toevoegen")
def add():
    return render_template("devices/add.html")


def _find_unregistered(serial: str, form: SerialForm) -> Device | None:
    device = db.session.scalar(select(Device).where(Device.serial == serial))
    if device is None:
        form.serial.errors.append("We kennen dit serienummer niet. Controleer het nummer op de doos of je aankoopbewijs.")
    elif device.owner_id == current_user.id:
        form.serial.errors.append("Dit apparaat staat al in je account.")
    elif device.owner_id is not None:
        form.serial.errors.append("Dit apparaat is al door iemand anders geregistreerd. Neem contact op met de klantenservice.")
    else:
        return device
    return None


@devices_bp.route("/toevoegen/serienummer", methods=["GET", "POST"])
def add_manual():
    form = SerialForm()
    if form.validate_on_submit():
        device = _find_unregistered(form.serial.data, form)
        if device:
            return redirect(url_for("devices.confirm", serial=device.serial, methode="handmatig"))
    return render_template("devices/add_manual.html", form=form)


@devices_bp.route("/toevoegen/qr", methods=["GET", "POST"])
def add_qr():
    form = SerialForm()
    if form.validate_on_submit():
        device = _find_unregistered(form.serial.data, form)
        if device:
            return redirect(url_for("devices.confirm", serial=device.serial, methode="qr"))
        flash(form.serial.errors[0], "error")
    return render_template("devices/add_qr.html", form=form)


@devices_bp.route("/toevoegen/bluetooth")
def add_bluetooth():
    nearby = db.session.scalars(
        select(Device).where(Device.nearby.is_(True), Device.owner_id.is_(None)).order_by(Device.id)
    ).all()
    return render_template("devices/add_bluetooth.html", nearby=nearby)


@devices_bp.route("/toevoegen/bevestigen", methods=["GET", "POST"])
def confirm():
    serial = request.values.get("serial", "")
    method = request.values.get("methode", "handmatig")
    if method not in REGISTRATION_METHODS:
        method = "handmatig"
    device = db.session.scalar(select(Device).where(Device.serial == serial))
    if device is None or device.owner_id is not None:
        flash("Dit apparaat kan niet (meer) worden toegevoegd.", "error")
        return redirect(url_for("devices.add"))

    if request.method == "POST":
        device.owner = current_user
        device.registration_method = method
        device.registered_at = _now()
        device.nearby = False
        aftersales.notify(current_user, "apparaat", f"{device.name} is toegevoegd aan je account.", _device_link(device))
        db.session.commit()
        flash(f"{device.name} is geregistreerd. Garantie loopt t/m {device.warranty_until:%d-%m-%Y}.", "success")
        return redirect(url_for("devices.detail", device_id=device.id))
    return render_template("devices/confirm.html", device=device, method=method)


@devices_bp.route("/<int:device_id>")
def detail(device_id: int):
    device = _own_device_or_404(device_id)
    from .models import Product

    accessories = db.session.scalars(
        select(Product).where(Product.is_active.is_(True), Product.category == "accessoire").order_by(Product.id).limit(4)
    ).all()
    return render_template(
        "devices/detail.html",
        device=device,
        health=aftersales.health_score(device),
        up_to_date=aftersales.software_up_to_date(device),
        latest=aftersales.LATEST_SOFTWARE,
        accessories=accessories,
        # Articles for this exact model first, then general ones (US-08).
        manuals=sorted(knowledge.for_models({device.name}, _language()), key=lambda a: not a.models)[:4],
    )


@devices_bp.post("/<int:device_id>/update")
def install_update(device_id: int):
    device = _own_device_or_404(device_id)
    if aftersales.software_up_to_date(device):
        flash("Je apparaat heeft al de nieuwste software.", "info")
    else:
        device.software_version = aftersales.LATEST_SOFTWARE
        db.session.commit()
        flash(f"Software-update naar v{aftersales.LATEST_SOFTWARE} is geïnstalleerd.", "success")
    return redirect(url_for("devices.detail", device_id=device.id))


@devices_bp.route("/<int:device_id>/health")
def health(device_id: int):
    device = _own_device_or_404(device_id)
    return render_template(
        "devices/health.html",
        device=device,
        health=aftersales.health_score(device),
        prediction=aftersales.battery_prediction(device),
        tips=aftersales.care_tips(device),
        impact=aftersales.impact_for(current_user),
        up_to_date=aftersales.software_up_to_date(device),
        trade_in_cents=aftersales.trade_in_value_cents(device),
    )


@devices_bp.route("/<int:device_id>/inruilen", methods=["GET", "POST"])
def trade_in(device_id: int):
    device = _own_device_or_404(device_id)
    value_cents = aftersales.trade_in_value_cents(device)
    if request.method == "POST":
        ticket = SupportTicket(
            user=current_user, device=device, type="Inruil", category="Inruil / refurbish",
            description="Inruilaanvraag via de Lifecycle Coach.", trade_in_value_cents=value_cents,
        )
        ticket.updates.append(TicketUpdate(status="Ontvangen", note="Inruilaanvraag ontvangen. Je krijgt een "
                                           "verzendlabel per e-mail.", author="service"))
        db.session.add(ticket)
        db.session.flush()
        aftersales.notify(current_user, "ticket", f"Inruilaanvraag {ticket.number} is ontvangen.",
                        url_for("support.ticket", ticket_id=ticket.id))
        db.session.commit()
        flash(f"Inruilaanvraag {ticket.number} is verstuurd.", "success")
        return redirect(url_for("support.ticket", ticket_id=ticket.id))
    from .utils import cents_to_decimal

    return render_template("devices/trade_in.html", device=device, value=cents_to_decimal(value_cents),
                           health=aftersales.health_score(device))


@devices_bp.post("/<int:device_id>/verwijderen")
def remove(device_id: int):
    device = _own_device_or_404(device_id)
    if any(t.is_open for t in device.tickets):
        flash("Dit apparaat heeft nog een openstaand verzoek en kan nu niet worden verwijderd.", "error")
        return redirect(url_for("devices.detail", device_id=device.id))
    name = device.name
    device.owner = None
    device.registration_method = None
    device.registered_at = None
    db.session.commit()
    flash(f"{name} is uit je account verwijderd.", "info")
    return redirect(url_for("devices.index"))


# =========================================================================== #
# Support: report, track, chatbot, contact, FAQ (US-12..16, US-35)
# =========================================================================== #
ATTACHMENT_TYPES = {
    "foto": {"jpg", "jpeg", "png", "webp", "gif", "heic"},
    "video": {"mp4", "mov", "webm"},
    "logbestand": {"txt", "log", "pdf", "json"},
}
MAX_ATTACHMENTS = 5
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024


def _attachment_kind(filename: str) -> str | None:
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    for kind, extensions in ATTACHMENT_TYPES.items():
        if extension in extensions:
            return kind
    return None


def _upload_dir() -> Path:
    path = Path(current_app.instance_path) / "uploads"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _check_attachments(files) -> tuple[list, str | None]:
    files = [f for f in files if f and f.filename]
    if len(files) > MAX_ATTACHMENTS:
        return [], f"Je kunt maximaal {MAX_ATTACHMENTS} bijlagen toevoegen."
    for upload in files:
        if _attachment_kind(upload.filename) is None:
            return [], f"'{upload.filename}' wordt niet ondersteund. Gebruik een foto, video of logbestand."
        upload.stream.seek(0, 2)
        size = upload.stream.tell()
        upload.stream.seek(0)
        if size > MAX_ATTACHMENT_BYTES:
            return [], f"'{upload.filename}' is groter dan 10 MB."
    return files, None


@support_bp.route("/")
def index():
    return render_template("support/index.html", faq=knowledge.faq(_language()),
                           open_count=sum(1 for t in current_user.tickets if t.is_open))


@support_bp.route("/melden", methods=["GET", "POST"])
def report():
    devices = current_user.devices
    if not devices:
        flash("Registreer eerst een apparaat; dan koppelen we je melding meteen aan garantie en status.", "info")
        return redirect(url_for("devices.add"))

    form = ReportForm()
    form.device_id.choices = [SelectChoice(value=d.id, label=f"{d.name} · {d.serial}") for d in devices]
    form.category.choices = [SelectChoice(value=c, label=c) for c in PROBLEM_CATEGORIES]
    if request.method == "GET":
        form.device_id.data = request.args.get("device_id", type=int) or devices[0].id
        if request.args.get("categorie") in PROBLEM_CATEGORIES:
            form.category.data = request.args["categorie"]

    if form.validate_on_submit():
        device = _own_device_or_404(form.device_id.data)
        files, error = _check_attachments(request.files.getlist(form.attachments.name))
        if error:
            form.attachments.errors = [error]
        else:
            diagnosis = aftersales.diagnose(device, form.category.data)
            ticket = SupportTicket(
                user=current_user, device=device, type=aftersales.ticket_type_for(device),
                category=form.category.data, description=form.description.data, diagnosis=diagnosis.finding,
            )
            ticket.updates.append(TicketUpdate(status="Ontvangen", note="Je melding is ontvangen en gekoppeld aan "
                                               "je apparaat en garantie.", author="service"))
            for upload in files:
                kind = _attachment_kind(upload.filename)
                stored = f"{uuid.uuid4().hex}.{upload.filename.rsplit('.', 1)[-1].lower()}"
                upload.save(_upload_dir() / stored)
                ticket.attachments.append(Attachment(stored_name=stored, original_name=upload.filename[:200], kind=kind))
            db.session.add(ticket)
            db.session.flush()
            aftersales.notify(current_user, "ticket", f"Je melding {ticket.number} is ontvangen.",
                            url_for("support.ticket", ticket_id=ticket.id))
            db.session.commit()
            flash(f"Melding {ticket.number} is verstuurd. Je volgt de status in Mijn verzoeken.", "success")
            return redirect(url_for("support.ticket", ticket_id=ticket.id))
    if form.errors or form.attachments.errors:
        flash("Controleer de gemarkeerde velden.", "error")

    diagnoses = {
        d.id: {c: asdict(aftersales.diagnose(d, c)) for c in PROBLEM_CATEGORIES} for d in devices
    }
    warranty = {d.id: (d.under_warranty, f"{d.warranty_until:%d-%m-%Y}") for d in devices}
    return render_template("support/report.html", form=form, diagnoses=diagnoses, warranty=warranty,
                           max_attachments=MAX_ATTACHMENTS)


@support_bp.post("/melden/opgelost")
def solved():
    category = request.form.get("category", "")[:30]
    db.session.add(SelfServiceEvent(user_id=current_user.id, source="diagnose", detail=category, helpful=True))
    db.session.commit()
    flash("Fijn dat het opgelost is! Er is geen melding aangemaakt.", "success")
    return redirect(url_for("support.index"))


@support_bp.route("/verzoeken")
def tickets():
    return render_template("support/tickets.html", tickets=current_user.tickets)


@support_bp.route("/verzoeken/<int:ticket_id>", methods=["GET", "POST"])
def ticket(ticket_id: int):
    ticket = _own_ticket_or_404(ticket_id)
    form = MessageForm()
    if form.validate_on_submit():
        ticket.updates.append(TicketUpdate(note=form.note.data, author="klant"))
        db.session.commit()
        flash("Je bericht is toegevoegd.", "success")
        return redirect(url_for("support.ticket", ticket_id=ticket.id))
    return render_template("support/ticket.html", ticket=ticket, form=form)


@support_bp.route("/bijlage/<int:attachment_id>")
def attachment(attachment_id: int):
    item = db.get_or_404(Attachment, attachment_id)
    if item.ticket.user_id != current_user.id and not current_user.is_admin:
        abort(404)
    return send_from_directory(_upload_dir(), item.stored_name, download_name=item.original_name)


# ---- Chatbot (US-15) -------------------------------------------------------------
CHAT_HISTORY_LIMIT = 30


def _chat_history() -> list[dict]:
    return session.get("chat", [])


def _action_url(key: str) -> str:
    device = aftersales.focus_device(current_user)
    if key == "tips" and device:
        return url_for("devices.health", device_id=device.id)
    if key == "afspraak":
        return url_for("support.report", categorie="Batterij", device_id=device.id if device else None)
    if key == "apparaat" and device:
        return url_for("devices.detail", device_id=device.id)
    return {
        "registreren": url_for("devices.add"),
        "mens": url_for("support.contact"),
        "verzoeken": url_for("support.tickets"),
        "bestellingen": url_for("account.orders"),
        "privacy": url_for("privacy.settings"),
    }.get(key, url_for("support.index"))


@support_bp.route("/assistent", methods=["GET", "POST"])
def assistant():
    history = _chat_history()
    if request.method == "POST":
        question = request.form.get("vraag", "").strip()[:500]
        if question:
            reply = aftersales.bot_reply(current_user, question)
            history.append({"from": "klant", "text": question})
            history.append({
                "from": "bot", "text": reply.text, "understood": reply.understood,
                "actions": [(label, _action_url(key)) for label, key in reply.actions],
                "id": secrets.token_hex(4),
            })
            session["chat"] = history[-CHAT_HISTORY_LIMIT:]
        return redirect(url_for("support.assistant", _anchor="einde"))
    return render_template("support/assistant.html", history=history)


@support_bp.post("/assistent/feedback")
def assistant_feedback():
    helpful = request.form.get("nuttig") == "ja"
    message_id = request.form.get("id", "")
    history = _chat_history()
    for message in history:
        if message.get("id") == message_id and "feedback" not in message:
            message["feedback"] = helpful
            db.session.add(SelfServiceEvent(user_id=current_user.id, source="chatbot",
                                            detail=message["text"][:200], helpful=helpful))
            db.session.commit()
    session["chat"] = history
    return redirect(url_for("support.assistant", _anchor="einde"))


@support_bp.post("/assistent/wissen")
def assistant_clear():
    session.pop("chat", None)
    return redirect(url_for("support.assistant"))


# --------------------------------------------------------------------------- #
# Knowledge library (US-08, US-09) and article ratings (US-35)
# --------------------------------------------------------------------------- #
def _language() -> str:
    # Choosing a language (US-27) is not in the prototype yet: everyone gets Dutch, falling back to English.
    return knowledge.DEFAULT_LANGUAGE


def _device_filter() -> tuple[str, set[str] | None, Device | None]:
    """'mijn' = all my models (default), 'alle' = no filter, a device id = only that model."""
    devices = list(current_user.devices)
    choice = request.args.get("apparaat", "mijn")
    if not devices or choice == "alle":
        return "alle", None, None
    if choice.isdigit():
        device = next((d for d in devices if d.id == int(choice)), None)
        if device:
            return choice, {device.name}, device
    return "mijn", {d.name for d in devices}, None


@support_bp.route("/kennisbank")
def knowledge_base():
    query = request.args.get("q", "").strip()[:100]
    choice, models, device = _device_filter()
    language = _language()
    if query:
        results = knowledge.search(query, models, language)
        suggestions = [] if results else knowledge.suggestions(models, language)
    else:
        results, suggestions = knowledge.for_models(models, language), []
    return render_template(
        "support/knowledge.html",
        query=query, results=results, suggestions=suggestions, choice=choice, device=device,
        topics=knowledge.TOPICS, titles={a.slug: a.title for a in knowledge.articles_for(language)},
    )


@support_bp.route("/kennisbank/artikel/<slug>")
def article(slug: str):
    item = knowledge.get_article(slug, _language())
    if item is None:
        abort(404)
    votes = dict(db.session.execute(
        select(ArticleFeedback.helpful, func.count()).where(ArticleFeedback.article_slug == slug)
        .group_by(ArticleFeedback.helpful)
    ).all())
    mine = db.session.scalar(select(ArticleFeedback).where(
        ArticleFeedback.user_id == current_user.id, ArticleFeedback.article_slug == slug))
    return render_template(
        "support/article.html", article=item, mine=mine,
        helpful_count=votes.get(True, 0), total_votes=sum(votes.values()),
        for_me=not item.models or bool({d.name for d in current_user.devices} & set(item.models)),
    )


@support_bp.post("/kennisbank/artikel/<slug>/beoordelen")
def rate_article(slug: str):
    if knowledge.get_article(slug, _language()) is None:
        abort(404)
    helpful = request.form.get("nuttig") == "ja"
    mine = db.session.scalar(select(ArticleFeedback).where(
        ArticleFeedback.user_id == current_user.id, ArticleFeedback.article_slug == slug))
    if mine:
        mine.helpful = helpful
    else:
        db.session.add(ArticleFeedback(user_id=current_user.id, article_slug=slug, helpful=helpful))
    db.session.commit()
    flash("Bedankt! Je beoordeling helpt ons de handleidingen te verbeteren.", "success")
    return redirect(url_for("support.article", slug=slug))


@support_bp.route("/contact", methods=["GET", "POST"])
def contact():
    form = ContactForm()
    history = _chat_history()
    if form.validate_on_submit():
        context = "\n".join(f"{'Klant' if m['from'] == 'klant' else 'Assistent'}: {m['text']}" for m in history)
        db.session.add(ContactRequest(user=current_user, channel=form.channel.data, phone=form.phone.data or "",
                                      message=form.message.data or "", chat_context=context))
        db.session.commit()
        if form.channel.data == "Terugbellen":
            flash("We bellen je binnen 2 werkuren terug. De medewerker ziet je chatgesprek.", "success")
        else:
            flash("Een medewerker neemt het gesprek zo over. Je krijgt een melding zodra die reageert.", "success")
        return redirect(url_for("support.index"))
    return render_template("support/contact.html", form=form, history=history)


# =========================================================================== #
# Privacy (US-24)
# =========================================================================== #
@privacy_bp.route("/privacy", methods=["GET", "POST"])
def settings():
    consents = {c.purpose: c for c in current_user.consents}
    if request.method == "POST":
        for purpose in CONSENT_PURPOSES:
            granted = request.form.get(purpose) == "on"
            consent = consents.get(purpose)
            if consent is None:
                consent = Consent(user=current_user, purpose=purpose)
                db.session.add(consent)
            if consent.granted != granted or consent.id is None:
                consent.granted = granted
                consent.updated_at = _now()
        db.session.commit()
        flash("Je privacy-instellingen zijn opgeslagen.", "success")
        return redirect(url_for("privacy.settings"))
    return render_template("account/privacy.html", purposes=CONSENT_PURPOSES,
                           granted={p for p, c in consents.items() if c.granted})


def _export_data(user) -> dict:
    return {
        "account": {"naam": user.name, "e-mail": user.email, "aangemaakt": user.created_at.isoformat(),
                    "tweestapsverificatie": user.two_factor_enabled},
        "toestemmingen": {c.purpose: c.granted for c in user.consents},
        "apparaten": [
            {"model": d.name, "serienummer": d.serial, "aankoopdatum": d.purchase_date.isoformat(),
             "garantie_tot": d.warranty_until.isoformat(), "software": d.software_version,
             "batterijgezondheid": d.battery_health}
            for d in user.devices
        ],
        "verzoeken": [
            {"nummer": t.number, "type": t.type, "categorie": t.category, "status": t.status,
             "omschrijving": t.description, "aangemaakt": t.created_at.isoformat()}
            for t in user.tickets
        ],
        "bestellingen": [
            {"nummer": o.number, "datum": o.created_at.isoformat(), "status": o.status, "totaal": str(o.total)}
            for o in user.orders
        ],
        "meldingen": [{"tekst": n.text, "datum": n.created_at.isoformat()} for n in user.notifications],
    }


@privacy_bp.route("/gegevens")
def my_data():
    return render_template("account/my_data.html", data=_export_data(current_user))


@privacy_bp.route("/gegevens/export")
def export():
    body = json.dumps(_export_data(current_user), ensure_ascii=False, indent=2)
    return Response(body, mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=time-square-gegevens.json"})


# --------------------------------------------------------------------------- #
# Two-factor authentication (US-23)
# --------------------------------------------------------------------------- #
@privacy_bp.route("/beveiliging")
def security_settings():
    return render_template("account/security.html", form=ConfirmPasswordForm())


@privacy_bp.route("/beveiliging/instellen", methods=["GET", "POST"])
def security_setup():
    if current_user.two_factor_enabled:
        return redirect(url_for("privacy.security_settings"))
    # The secret is only saved on the account once the customer has proven the app works.
    secret = session.get("totp_setup") or security.new_secret()
    session["totp_setup"] = secret
    form = TwoFactorForm()
    if form.validate_on_submit():
        if security.verify(secret, form.code.data):
            current_user.totp_secret = secret
            session.pop("totp_setup", None)
            aftersales.notify(current_user, "account", "Tweestapsverificatie is aangezet voor je account.",
                              url_for("privacy.security_settings"))
            db.session.commit()
            flash("Tweestapsverificatie staat aan. Vanaf nu vragen we bij het inloggen om een code.", "success")
            return redirect(url_for("privacy.security_settings"))
        form.code.errors.append("Deze code klopt niet. Scan de QR-code opnieuw of controleer de tijd op je telefoon.")
    qr_svg = None
    try:
        import segno

        qr_svg = segno.make(security.provisioning_uri(secret, current_user.email), error="m").svg_inline(
            scale=4, dark="#0B0B0C", light="#FFFFFF")
    except ImportError:
        pass
    return render_template("account/security_setup.html", form=form, qr_svg=qr_svg,
                           secret=security.format_secret(secret))


@privacy_bp.post("/beveiliging/uitzetten")
def security_disable():
    form = ConfirmPasswordForm()
    if form.validate_on_submit() and current_user.check_password(form.password.data):
        current_user.totp_secret = None
        aftersales.notify(current_user, "account", "Tweestapsverificatie is uitgezet voor je account.",
                          url_for("privacy.security_settings"))
        db.session.commit()
        flash("Tweestapsverificatie staat uit.", "info")
        return redirect(url_for("privacy.security_settings"))
    if form.validate_on_submit():
        form.password.errors.append("Dit wachtwoord klopt niet.")
    return render_template("account/security.html", form=form)


@privacy_bp.route("/verwijderen", methods=["GET", "POST"])
def delete_account():
    form = DeleteAccountForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.password.data):
            form.password.errors.append("Dit wachtwoord klopt niet.")
        else:
            user = current_user._get_current_object()
            # Orders are kept (tax law) but no longer linked to a name; everything else is removed.
            for device in list(user.devices):
                device.owner = None
                device.registration_method = None
                device.registered_at = None
            for ticket in user.tickets:
                ticket.description = "(verwijderd op verzoek van de klant)"
            user.name = "Verwijderde gebruiker"
            user.email = f"verwijderd-{user.id}-{secrets.token_hex(4)}@example.invalid"
            user.set_password(secrets.token_urlsafe(32))
            user.totp_secret = None
            user.consents.clear()
            user.notifications.clear()
            user.contact_requests.clear()
            db.session.commit()
            logout_user()
            session.clear()
            flash("Je account en gegevens zijn verwijderd.", "info")
            return redirect(url_for("shop.home"))
    return render_template("account/delete.html", form=form)


# =========================================================================== #
# Service desk (admin)
# =========================================================================== #
@admin_bp.route("/service")
def tickets():
    status = request.args.get("status", "")
    stmt = select(SupportTicket).order_by(SupportTicket.created_at.desc())
    if status == "open":
        stmt = stmt.where(SupportTicket.status != "Afgerond")
    return render_template("admin/tickets.html", tickets=db.session.scalars(stmt).all(), status=status)


@admin_bp.route("/service/<int:ticket_id>", methods=["GET", "POST"])
def ticket_detail(ticket_id: int):
    ticket = db.get_or_404(SupportTicket, ticket_id)
    form = TicketStatusForm()
    form.status.choices = [SelectChoice(value=s, label=s) for s in ticket.statuses]
    if request.method == "GET":
        form.status.data = ticket.status
    if form.validate_on_submit():
        changed = form.status.data != ticket.status
        if not changed and not form.note.data:
            flash("Er is niets gewijzigd.", "info")
        else:
            ticket.updates.append(TicketUpdate(status=form.status.data if changed else None,
                                               note=form.note.data or "", author="service"))
            if changed:
                ticket.status = form.status.data
                _apply_completion(ticket)
                aftersales.notify(ticket.user, "ticket", f"Je verzoek {ticket.number} staat nu op '{ticket.status}'.",
                                url_for("support.ticket", ticket_id=ticket.id))
            db.session.commit()
            flash(f"{ticket.number} is bijgewerkt.", "success")
        return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))
    return render_template("admin/ticket_detail.html", ticket=ticket, form=form)


def _apply_completion(ticket: SupportTicket) -> None:
    """A finished repair restores the device; a finished trade-in hands it back to us."""
    if ticket.status != "Afgerond":
        return
    device = ticket.device
    if ticket.type == "Inruil":
        device.owner = None
        device.registration_method = None
        device.registered_at = None
    elif ticket.category == "Batterij":
        device.battery_health = 100
        device.charge_cycles = 0
    elif ticket.category == "Sensor":
        device.sensors_ok = True


@admin_bp.route("/contact")
def contacts():
    items = db.session.scalars(
        select(ContactRequest).order_by(ContactRequest.handled, ContactRequest.created_at.desc())
    ).all()
    return render_template("admin/contacts.html", contacts=items)


@admin_bp.post("/contact/<int:contact_id>/afgehandeld")
def contact_handled(contact_id: int):
    item = db.get_or_404(ContactRequest, contact_id)
    item.handled = True
    db.session.commit()
    flash("Contactverzoek is afgehandeld.", "success")
    return redirect(url_for("admin.contacts"))


@admin_bp.route("/demo-qr")
def demo_qr():
    """QR codes of unregistered devices, to try the scanner during a demo."""
    devices = db.session.scalars(select(Device).where(Device.owner_id.is_(None)).order_by(Device.id)).all()
    codes = []
    for device in devices:
        svg = None
        try:
            import segno

            svg = segno.make(f"TS:{device.serial}", error="m").svg_inline(scale=4, dark="#0B0B0C", light="#FFFFFF")
        except ImportError:
            pass
        codes.append((device, svg))
    return render_template("admin/demo_qr.html", codes=codes)


def unread_notifications() -> int:
    if not current_user.is_authenticated:
        return 0
    return db.session.query(Notification.id).filter(Notification.user_id == current_user.id,
                                                    Notification.read.is_(False)).count()
