"""End-to-end tests for the after-sales user stories (US numbers from 06-user-stories.md).

Run with:  python -m unittest -v
"""
import io
import json
import tempfile
import unittest
from datetime import date, timedelta

from sqlalchemy import func, select

from app import aftersales, create_app
from app.extensions import db
from app.models import (
    ROLE_ADMIN,
    ROLE_CUSTOMER,
    Consent,
    ContactRequest,
    Device,
    Notification,
    Product,
    SelfServiceEvent,
    SupportTicket,
    User,
)
from tests.test_shop import PASSWORD, TestConfig


class AfterSalesTestCase(unittest.TestCase):
    def setUp(self):
        self.instance = tempfile.TemporaryDirectory()
        self.app = create_app(TestConfig)
        self.app.instance_path = self.instance.name  # uploads go to a temporary folder
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.client = self.app.test_client()

        self.watch = Product(name="Pulse S2 Smartwatch", category="smartwatch", price_cents=22900, stock=5,
                             description="Smartwatch", image_url="img/hero.svg")
        self.band = Product(name="Sportband Siliconen Zwart", category="accessoire", price_cents=2495, stock=10,
                            description="Band", image_url="img/hero.svg")
        self.admin = User(name="Admin Test", email="admin@example.com", role=ROLE_ADMIN)
        self.customer = User(name="Sanne Test", email="klant@example.com", role=ROLE_CUSTOMER)
        self.other = User(name="Ander Test", email="ander@example.com", role=ROLE_CUSTOMER)
        for user in (self.admin, self.customer, self.other):
            user.set_password(PASSWORD)
        today = date.today()
        self.free = Device(serial="PS2-1004-5521", product=self.watch, purchase_date=today - timedelta(days=10),
                           nearby=True)
        self.old = Device(serial="SRG-3301-4410", product=self.watch, purchase_date=today - timedelta(days=1100),
                          software_version="3.1", battery_health=66, sensors_ok=False)
        self.mine = Device(serial="PS2-0042-8831", product=self.watch, purchase_date=today - timedelta(days=360),
                           software_version="3.2", battery_health=72, charge_cycles=300, owner=self.customer)
        self.theirs = Device(serial="PS2-9999-0001", product=self.watch, purchase_date=today, owner=self.other)
        db.session.add_all([self.watch, self.band, self.admin, self.customer, self.other,
                            self.free, self.old, self.mine, self.theirs])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.ctx.pop()
        self.instance.cleanup()

    def login(self, email="klant@example.com"):
        self.client.post("/uitloggen")
        return self.client.post("/inloggen", data={"email": email, "password": PASSWORD})

    def report(self, **overrides):
        data = {"device_id": self.mine.id, "category": "Batterij",
                "description": "Mijn horloge is binnen een dag leeg."}
        data.update(overrides)
        return self.client.post("/hulp/melden", data=data, content_type="multipart/form-data")

    # ---- login required ------------------------------------------------------
    def test_app_pages_require_login(self):
        for url in ("/dashboard", "/apparaten/", "/hulp/", "/hulp/assistent", "/account/privacy", "/meldingen"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn("/inloggen", response.headers["Location"])

    # ---- US-01..03: register a device ----------------------------------------
    def test_register_by_serial_number(self):
        self.login()
        response = self.client.post("/apparaten/toevoegen/serienummer", data={"serial": " ps2 1004 5521 "})
        self.assertIn("/apparaten/toevoegen/bevestigen", response.headers["Location"])
        html = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("Apparaat gevonden", html)
        self.client.post("/apparaten/toevoegen/bevestigen", data={"serial": "PS2-1004-5521", "methode": "handmatig"})
        db.session.refresh(self.free)
        self.assertEqual(self.free.owner_id, self.customer.id)
        self.assertEqual(self.free.registration_method, "handmatig")

    def test_register_by_qr_code_content(self):
        self.login()
        response = self.client.post("/apparaten/toevoegen/qr", data={"serial": "TS:PS2-1004-5521"})
        self.assertIn("methode=qr", response.headers["Location"])

    def test_bluetooth_lists_only_nearby_unregistered_devices(self):
        self.login()
        html = self.client.get("/apparaten/toevoegen/bluetooth").get_data(as_text=True)
        self.assertIn("PS2-1004-5521", html)
        self.assertNotIn("SRG-3301-4410", html)  # not nearby
        self.assertNotIn("PS2-9999-0001", html)  # already registered

    def test_cannot_register_unknown_or_taken_device(self):
        self.login()
        html = self.client.post("/apparaten/toevoegen/serienummer", data={"serial": "XXX-0000-0000"}).get_data(as_text=True)
        self.assertIn("We kennen dit serienummer niet", html)
        html = self.client.post("/apparaten/toevoegen/serienummer", data={"serial": "PS2-9999-0001"}).get_data(as_text=True)
        self.assertIn("al door iemand anders geregistreerd", html)
        self.client.post("/apparaten/toevoegen/bevestigen", data={"serial": "PS2-9999-0001"})
        db.session.refresh(self.theirs)
        self.assertEqual(self.theirs.owner_id, self.other.id)

    def test_other_customers_device_is_not_visible(self):
        self.login()
        self.assertEqual(self.client.get(f"/apparaten/{self.theirs.id}").status_code, 404)

    # ---- US-04..07, US-17: dashboard, details and notifications ---------------
    def test_dashboard_shows_devices_and_creates_proactive_notifications(self):
        self.login()
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Pulse S2 Smartwatch", html)
        self.assertIn("Update beschikbaar", html)
        texts = db.session.scalars(select(Notification.text).where(Notification.user_id == self.customer.id)).all()
        self.assertTrue(any("Software-update v3.3" in t for t in texts))
        self.assertTrue(any("Batterij" in t for t in texts))
        # Visiting again does not create duplicates.
        self.client.get("/")
        self.assertEqual(len(texts), db.session.scalar(select(func.count(Notification.id))))

    def test_software_update_raises_health_score(self):
        before = aftersales.health_score(self.mine).score
        self.login()
        self.client.post(f"/apparaten/{self.mine.id}/update")
        db.session.refresh(self.mine)
        self.assertEqual(self.mine.software_version, aftersales.LATEST_SOFTWARE)
        self.assertGreater(aftersales.health_score(self.mine).score, before)

    # ---- US-29..31: Health Score, prediction, trade-in -------------------------
    def test_health_score_rules(self):
        healthy = aftersales.health_score(self.free)  # new: 100% battery, sensors ok, latest software
        self.assertEqual(healthy.score, 100)
        worn = aftersales.health_score(self.old)
        self.assertLess(worn.score, 60)
        self.assertEqual(worn.label, "Actie nodig")

    def test_battery_prediction_and_health_page(self):
        prediction = aftersales.battery_prediction(self.mine)
        self.assertLessEqual(prediction.months_left, 2)
        self.login()
        html = self.client.get(f"/apparaten/{self.mine.id}/health").get_data(as_text=True)
        self.assertIn("aan vervanging toe", html)
        self.assertIn("Duurzame Wearable Expert", html)

    def test_trade_in_creates_ticket_and_releases_device_when_done(self):
        self.login()
        self.client.post(f"/apparaten/{self.mine.id}/inruilen")
        ticket = db.session.scalar(select(SupportTicket))
        self.assertEqual(ticket.type, "Inruil")
        self.assertGreater(ticket.trade_in_value_cents, 0)
        self.login("admin@example.com")
        self.client.post(f"/beheer/service/{ticket.id}", data={"status": "Afgerond", "note": "Tegoed gestort."})
        db.session.refresh(self.mine)
        self.assertIsNone(self.mine.owner_id)

    # ---- US-12..14, US-33: report a problem, track it, service desk -------------
    def test_report_problem_with_diagnosis_and_attachment(self):
        self.login()
        response = self.report(attachments=[(io.BytesIO(b"foto"), "scherm.jpg"), (io.BytesIO(b"log"), "sync.log")])
        ticket = db.session.scalar(select(SupportTicket))
        self.assertIn(f"/hulp/verzoeken/{ticket.id}", response.headers["Location"])
        self.assertEqual(ticket.type, "Garantie")  # bought < 2 years ago
        self.assertIn("Batterijgezondheid 72%", ticket.diagnosis)
        self.assertEqual(sorted(a.kind for a in ticket.attachments), ["foto", "logbestand"])
        html = self.client.get(f"/hulp/verzoeken/{ticket.id}").get_data(as_text=True)
        self.assertIn(ticket.number, html)
        self.assertIn("scherm.jpg", html)

    def test_report_rejects_bad_attachments_and_short_description(self):
        self.login()
        html = self.report(attachments=[(io.BytesIO(b"x"), "virus.exe")]).get_data(as_text=True)
        self.assertIn("wordt niet ondersteund", html)
        html = self.report(description="kapot").get_data(as_text=True)
        self.assertIn("10 tot 2000 tekens", html)
        self.assertEqual(db.session.scalar(select(func.count(SupportTicket.id))), 0)

    def test_expired_warranty_becomes_paid_repair(self):
        self.old.owner = self.customer
        db.session.commit()
        self.login()
        self.report(device_id=self.old.id, category="Sensor")
        self.assertEqual(db.session.scalar(select(SupportTicket.type)), "Reparatie")

    def test_problem_solved_by_selfservice_creates_no_ticket(self):
        self.login()
        self.client.post("/hulp/melden/opgelost", data={"category": "Verbinding"})
        self.assertEqual(db.session.scalar(select(func.count(SupportTicket.id))), 0)
        self.assertEqual(db.session.scalar(select(SelfServiceEvent.source)), "diagnose")

    def test_status_change_notifies_customer_and_repair_restores_battery(self):
        self.login()
        self.report()
        ticket = db.session.scalar(select(SupportTicket))
        self.login("admin@example.com")
        self.client.post(f"/beheer/service/{ticket.id}", data={"status": "Reparatie", "note": "Nieuwe batterij."})
        self.client.post(f"/beheer/service/{ticket.id}", data={"status": "Afgerond", "note": ""})
        db.session.refresh(self.mine)
        self.assertEqual(self.mine.battery_health, 100)
        texts = db.session.scalars(select(Notification.text)).all()
        self.assertTrue(any("staat nu op 'Reparatie'" in t for t in texts))
        self.login()
        html = self.client.get(f"/hulp/verzoeken/{ticket.id}").get_data(as_text=True)
        self.assertIn("Nieuwe batterij.", html)

    def test_customer_cannot_see_other_tickets_or_service_desk(self):
        self.login("ander@example.com")
        self.client.post("/hulp/melden", data={"device_id": self.theirs.id, "category": "Anders",
                                               "description": "Het scherm flikkert soms."})
        ticket = db.session.scalar(select(SupportTicket))
        self.login()
        self.assertEqual(self.client.get(f"/hulp/verzoeken/{ticket.id}").status_code, 404)
        self.assertEqual(self.client.get("/beheer/service").status_code, 403)

    # ---- US-15, US-16: chatbot and talking to a person ----------------------------
    def test_chatbot_uses_device_data(self):
        reply = aftersales.bot_reply(self.customer, "Mijn batterij is snel leeg")
        self.assertIn("72% batterijgezondheid", reply.text)
        self.assertIn(("Mens spreken", "mens"), reply.actions)
        self.assertFalse(aftersales.bot_reply(self.customer, "Wat is de hoofdstad van Peru?").understood)

    def test_chat_feedback_and_escalation_with_context(self):
        self.login()
        self.client.post("/hulp/assistent", data={"vraag": "Mijn batterij is snel leeg"})
        with self.client.session_transaction() as session:
            message_id = session["chat"][-1]["id"]
        self.client.post("/hulp/assistent/feedback", data={"id": message_id, "nuttig": "ja"})
        self.assertTrue(db.session.scalar(select(SelfServiceEvent.helpful)))
        html = self.client.post("/hulp/contact", data={"channel": "Terugbellen", "phone": ""}).get_data(as_text=True)
        self.assertIn("Vul je telefoonnummer in", html)
        self.client.post("/hulp/contact", data={"channel": "Terugbellen", "phone": "06 12345678"})
        request = db.session.scalar(select(ContactRequest))
        self.assertIn("Klant: Mijn batterij is snel leeg", request.chat_context)

    # ---- US-24: privacy ---------------------------------------------------------
    def test_recommendations_only_with_consent(self):
        self.login()
        self.assertNotIn("Sportband Siliconen Zwart", self.client.get("/").get_data(as_text=True))
        self.client.post("/account/privacy", data={"personalisatie": "on"})
        self.assertTrue(db.session.scalar(select(Consent.granted).where(Consent.purpose == "personalisatie")))
        self.assertIn("Sportband Siliconen Zwart", self.client.get("/").get_data(as_text=True))
        self.client.post("/account/privacy", data={})
        self.assertNotIn("Sportband Siliconen Zwart", self.client.get("/").get_data(as_text=True))

    def test_data_export_contains_devices(self):
        self.login()
        response = self.client.get("/account/gegevens/export")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        data = json.loads(response.get_data(as_text=True))
        self.assertEqual(data["apparaten"][0]["serienummer"], "PS2-0042-8831")

    def test_delete_account_anonymises_and_releases_devices(self):
        self.login()
        html = self.client.post("/account/verwijderen", data={"password": "fout", "confirm": "y"}).get_data(as_text=True)
        self.assertIn("Dit wachtwoord klopt niet", html)
        self.client.post("/account/verwijderen", data={"password": PASSWORD, "confirm": "y"})
        db.session.refresh(self.customer)
        db.session.refresh(self.mine)
        self.assertEqual(self.customer.name, "Verwijderde gebruiker")
        self.assertIsNone(self.mine.owner_id)
        self.assertEqual(self.login().status_code, 200)  # old login no longer works (form shown again)


if __name__ == "__main__":
    unittest.main()
