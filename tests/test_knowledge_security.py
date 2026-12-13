"""Tests for the knowledge library (US-08, US-09, US-35) and two-factor login (US-23).

Run with:  python -m unittest -v
"""
import time
import unittest
from datetime import date, datetime, timedelta, timezone

from app import create_app, knowledge, security
from app.extensions import db
from app.models import ROLE_CUSTOMER, ArticleFeedback, Device, Product, User
from tests.test_shop import PASSWORD, TestConfig


class KnowledgeRulesTest(unittest.TestCase):
    """Search and content rules, without the web layer."""

    def test_every_video_has_subtitles(self):
        videos = [a for a in knowledge.ARTICLES if a.type == "Video"]
        self.assertTrue(videos)
        self.assertTrue(all(v.subtitles for v in videos))
        with self.assertRaises(ValueError):
            knowledge.Article("x", "nl", "Video", "Batterij", "Zonder ondertiteling", "", ("stap",))

    def test_own_language_with_english_fallback(self):
        dutch = knowledge.get_article("batterij-optimaal-laden", "nl")
        self.assertEqual(dutch.language, "nl")
        english_only = knowledge.get_article("stride-gps-calibrate", "nl")
        self.assertEqual(english_only.language, "en")
        self.assertEqual(len({a.key for a in knowledge.articles_for("nl")}), len(knowledge.articles_for("nl")))

    def test_only_content_for_my_model(self):
        items = knowledge.for_models({knowledge.STRIDE})
        self.assertTrue(all(not a.models or knowledge.STRIDE in a.models for a in items))
        self.assertNotIn("pulse-active-waterdicht", [a.slug for a in items])

    def test_search_ranks_relevant_results_first(self):
        results = knowledge.search("batterij laadt niet", {knowledge.PULSE_S2})
        self.assertTrue(results)
        self.assertIn(results[0].topic, {"Batterij"})

    def test_search_tolerates_typos(self):
        self.assertIn("opnieuw-koppelen", [a.slug for a in knowledge.search("blutooth koppelen")])
        self.assertIn("batterijbeheer", [a.slug for a in knowledge.search("baterij")])

    def test_search_without_results_and_speed(self):
        start = time.perf_counter()
        self.assertEqual(knowledge.search("hoofdstad van peru"), [])
        self.assertLess(time.perf_counter() - start, 1.0)  # US-09: results within 1 second
        self.assertTrue(knowledge.suggestions({knowledge.PULSE_S2}))


class TotpTest(unittest.TestCase):
    def test_rfc6238_test_vector(self):
        # RFC 6238, SHA-1 secret "12345678901234567890", time 59 -> 94287082 (last 6 digits).
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(security.totp(secret, at=59), "287082")
        self.assertTrue(security.verify(secret, "287 082", at=59))
        self.assertTrue(security.verify(secret, "287082", at=59 + 30))  # one step of clock drift is fine
        self.assertFalse(security.verify(secret, "287082", at=59 + 120))
        self.assertFalse(security.verify(secret, "12345", at=59))

    def test_provisioning_uri(self):
        uri = security.provisioning_uri("ABC", "klant@example.com")
        self.assertTrue(uri.startswith("otpauth://totp/Time%20Square%3Aklant%40example.com?secret=ABC"))


class WebTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.client = self.app.test_client()
        self.watch = Product(name=knowledge.PULSE_S2, category="smartwatch", price_cents=22900, stock=5,
                             description="Smartwatch", image_url="img/hero.svg")
        self.customer = User(name="Sanne Test", email="klant@example.com", role=ROLE_CUSTOMER)
        self.customer.set_password(PASSWORD)
        self.device = Device(serial="PS2-0042-8831", product=self.watch, purchase_date=date.today(),
                             owner=self.customer)
        db.session.add_all([self.watch, self.customer, self.device])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.ctx.pop()

    def login(self, password=PASSWORD):
        return self.client.post("/inloggen", data={"email": "klant@example.com", "password": password})

    def logged_in(self) -> bool:
        return self.client.get("/dashboard").status_code == 200


class KnowledgePagesTest(WebTestCase):
    # ---- US-08: manuals per device -----------------------------------------
    def test_device_page_shows_manuals_for_that_model(self):
        self.login()
        html = self.client.get(f"/apparaten/{self.device.id}").get_data(as_text=True)
        self.assertIn("Handleidingen & tutorials", html)
        self.assertIn("Pulse S2: aan de slag", html)
        self.assertNotIn("Calibrating the GPS", html)  # Stride Run only

    def test_video_article_shows_subtitles_and_english_fallback_is_marked(self):
        self.login()
        video = self.client.get("/hulp/kennisbank/artikel/batterij-optimaal-laden").get_data(as_text=True)
        self.assertIn("Ondertiteling", video)
        self.assertIn("CC NL · EN", video)
        english = self.client.get("/hulp/kennisbank/artikel/stride-gps-calibrate").get_data(as_text=True)
        self.assertIn("nog niet vertaald", english)
        self.assertEqual(self.client.get("/hulp/kennisbank/artikel/bestaat-niet").status_code, 404)

    # ---- US-09: search -------------------------------------------------------
    def test_search_filters_on_my_device(self):
        self.login()
        html = self.client.get("/hulp/kennisbank?q=zwemmen").get_data(as_text=True)
        self.assertIn("Niets gevonden", html)  # swimming article is for the Pulse Active, not my Pulse S2
        html = self.client.get("/hulp/kennisbank?q=zwemmen&apparaat=alle").get_data(as_text=True)
        self.assertIn("Kan ik zwemmen met de Pulse Active Tracker?", html)

    def test_no_results_offers_chatbot_and_suggestions(self):
        self.login()
        html = self.client.get("/hulp/kennisbank?q=hoofdstad+van+peru").get_data(as_text=True)
        self.assertIn("Vraag de assistent", html)
        self.assertIn("Misschien helpt dit", html)

    def test_search_with_typo_finds_manual(self):
        self.login()
        html = self.client.get("/hulp/kennisbank?q=blutooth").get_data(as_text=True)
        self.assertIn("Tutorial: opnieuw koppelen met je telefoon", html)

    # ---- US-35: rate an article ---------------------------------------------
    def test_rate_article_once_per_customer(self):
        self.login()
        url = "/hulp/kennisbank/artikel/opnieuw-koppelen/beoordelen"
        self.client.post(url, data={"nuttig": "ja"})
        self.client.post(url, data={"nuttig": "nee"})  # changing your mind replaces the vote
        votes = db.session.query(ArticleFeedback).all()
        self.assertEqual(len(votes), 1)
        self.assertFalse(votes[0].helpful)
        html = self.client.get("/hulp/kennisbank/artikel/opnieuw-koppelen").get_data(as_text=True)
        self.assertIn("0 van 1 mensen vonden dit nuttig", html)

    def test_knowledge_base_requires_login(self):
        response = self.client.get("/hulp/kennisbank")
        self.assertIn("/inloggen", response.headers["Location"])


class TwoFactorTest(WebTestCase):
    def enable_2fa(self) -> str:
        self.login()
        self.client.get("/account/beveiliging/instellen")
        with self.client.session_transaction() as session:
            secret = session["totp_setup"]
        response = self.client.post("/account/beveiliging/instellen", data={"code": security.totp(secret)})
        self.assertIn("/account/beveiliging", response.headers["Location"])
        self.client.post("/uitloggen")
        return secret

    # ---- US-23: second factor ------------------------------------------------
    def test_setup_requires_a_valid_code(self):
        self.login()
        html = self.client.get("/account/beveiliging/instellen").get_data(as_text=True)
        self.assertIn("<svg", html)  # QR code for the authenticator app
        self.client.post("/account/beveiliging/instellen", data={"code": "000000"})
        db.session.refresh(self.customer)
        self.assertFalse(self.customer.two_factor_enabled)

    def test_login_with_second_factor(self):
        secret = self.enable_2fa()
        response = self.login()
        self.assertIn("/inloggen/verificatie", response.headers["Location"])
        self.assertFalse(self.logged_in())  # password alone is not enough
        response = self.client.post("/inloggen/verificatie", data={"code": security.totp(secret)})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.logged_in())

    def test_wrong_code_does_not_log_in(self):
        self.enable_2fa()
        self.login()
        html = self.client.post("/inloggen/verificatie", data={"code": "000000"}).get_data(as_text=True)
        self.assertIn("Deze code klopt niet", html)
        self.assertFalse(self.logged_in())

    def test_verification_page_without_password_step_redirects(self):
        response = self.client.get("/inloggen/verificatie")
        self.assertIn("/inloggen", response.headers["Location"])

    def test_disable_requires_password(self):
        secret = self.enable_2fa()
        self.login()
        self.client.post("/inloggen/verificatie", data={"code": security.totp(secret)})
        self.client.post("/account/beveiliging/uitzetten", data={"password": "fout"})
        db.session.refresh(self.customer)
        self.assertTrue(self.customer.two_factor_enabled)
        self.client.post("/account/beveiliging/uitzetten", data={"password": PASSWORD})
        db.session.refresh(self.customer)
        self.assertFalse(self.customer.two_factor_enabled)

    # ---- US-23: lockout after 5 failed attempts --------------------------------
    def test_account_locked_after_five_wrong_passwords(self):
        for _ in range(4):
            self.login(password="fout")
        html = self.login(password="fout").get_data(as_text=True)
        self.assertIn("tijdelijk geblokkeerd", html)
        html = self.login().get_data(as_text=True)  # even the right password is refused now
        self.assertIn("tijdelijk geblokkeerd", html)
        self.assertFalse(self.logged_in())

    def test_lock_expires_and_success_resets_counter(self):
        self.customer.locked_until = datetime.now(timezone.utc) - timedelta(minutes=1)
        self.customer.failed_logins = 3
        db.session.commit()
        self.login()
        self.assertTrue(self.logged_in())
        db.session.refresh(self.customer)
        self.assertEqual(self.customer.failed_logins, 0)

    def test_wrong_codes_count_towards_lockout(self):
        self.enable_2fa()
        for _ in range(5):
            self.login()
            self.client.post("/inloggen/verificatie", data={"code": "000000"})
        db.session.refresh(self.customer)
        self.assertGreater(self.customer.lock_minutes_left(), 0)


if __name__ == "__main__":
    unittest.main()
