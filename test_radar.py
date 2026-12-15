import json
import unittest
from datetime import date

import radar

CONFIG = json.loads((radar.HERE / "config.json").read_text())

# Wording summarised from news coverage of the event that was missed.
VOICE = {
    "title": "Scaler and Wispr Flow launch 'India Runs on Voice', a nationwide hackathon "
             "to build voice-first solutions for Bharat",
    "url": "https://hackos.scaler.com/wispr/",
    "content": "Free to enter for students and professionals. Registrations close on "
               "27 November 2026. The top teams reach a 24-hour finale in Bengaluru.",
}


def judge(title, content="", today=date(2026, 12, 14)):
    return radar.judge({"title": title, "content": content, "url": "https://sample.devfolio.co/"},
                       CONFIG, today)


class RadarTest(unittest.TestCase):
    def test_catches_the_missed_hackathon(self):
        item = radar.judge(VOICE, CONFIG, date(2026, 11, 19))
        self.assertIsNotNone(item)
        self.assertEqual(item["deadline"], date(2026, 11, 27))
        self.assertTrue(item["bengaluru"])
        self.assertIn("Scaler", item["companies"])

    def test_flags_closing_soon(self):
        self.assertTrue(radar.judge(VOICE, CONFIG, date(2026, 11, 24))["closing"])

    def test_drops_closed_registration(self):
        self.assertIsNone(radar.judge(VOICE, CONFIG, date(2026, 12, 14)))

    def test_deadline_in_next_year(self):
        found = radar.find_deadline("Register by January 5", date(2026, 12, 14))
        self.assertEqual(found, date(2027, 1, 5))

    def test_skips_events_that_are_not_hackathons(self):
        self.assertIsNone(judge("AI agents meetup in Bengaluru"))

    def test_skips_noise(self):
        self.assertIsNone(judge("Free AI webinar and hackathon tips, Bengaluru"))
        self.assertIsNone(judge("AI meetup in Pune"))
        self.assertIsNone(judge("Bengaluru AI hackathon 2025"))
        self.assertIsNone(judge("Winners announced for Bengaluru AI hackathon"))
        self.assertIsNone(judge("Bengaluru food summit", "Chefs said it was tasty."))

    def test_skips_guides_other_cities_news_and_list_pages(self):
        self.assertIsNone(judge("Google Hackathons 2027: Expected Dates and How to Prepare", "India"))
        self.assertIsNone(judge("AI Events in Bengaluru hackathon"))
        self.assertIsNone(judge("OpenAI hackathon | London", "Also Bengaluru."))
        for url in ["https://www.youtube.com/watch?v=1", "https://www.aninews.in/news/hackathon",
                    "https://devfolio.co/blog", "https://unstop.com/hackathons"]:
            self.assertIsNone(radar.judge(dict(VOICE, url=url), CONFIG, date(2026, 11, 19)))

    def test_passing_mention_goes_to_other_section(self):
        item = judge("AI hackathon in Bengaluru", "Use OpenAI or Amazon tools. Finale on Google Meet.")
        self.assertEqual(item["companies"], [])
        top, other = radar.pick([item], CONFIG)
        self.assertEqual((top, other), ([], [item]))

    def test_company_in_title_or_named_as_organiser(self):
        self.assertEqual(judge("Dell AI hackathon in Bengaluru")["companies"], ["Dell"])
        item = judge("AI hackathon in Bengaluru", "Hosted by Microsoft.")
        self.assertEqual(item["companies"], ["Microsoft"])

    def test_skips_school_only(self):
        self.assertIsNone(judge("CSAIC AI hackathon", "An online hackathon for school students across India."))
        self.assertIsNotNone(judge("AI hackathon Bengaluru", "For school and college students."))

    def test_every_company_is_searched_over_two_days(self):
        both = radar.company_searches(CONFIG, date(2026, 12, 14)) \
            + radar.company_searches(CONFIG, date(2026, 12, 15))
        self.assertEqual(sorted(s["query"].split()[0] for s in both), sorted(CONFIG["watch"]))

    def test_news_headline_gets_a_follow_up_search(self):
        news = {"title": "Atlassian announces AI hackathon in India", "url": "https://news.example.com/a"}
        found = radar.follow_ups([news, dict(news)], CONFIG, [])
        self.assertEqual([s["query"] for s in found], [news["title"]])
        self.assertEqual(radar.follow_ups([news], CONFIG, [{"title": news["title"]}]), [])
        repo = {"title": "GitHub - someone/ai-hackathon", "url": "https://github.com/someone/ai-hackathon"}
        self.assertEqual(radar.follow_ups([repo], CONFIG, []), [])

    def test_page_shows_registration_over(self):
        page = "Registration Deadline 25 Apr'26, 11:59 PM IST Grand Finale 17 May 26 Updated On: 15 Dec 26"
        self.assertEqual(radar.page_status(page, date(2026, 12, 15)), "closed")

    def test_page_status_other_layouts(self):
        today = date(2026, 12, 15)
        self.assertEqual(radar.page_status("LAST DATE TO REGISTER Sun 20 Dec 2026", today), "open")
        self.assertEqual(radar.page_status("Event dates Nov 22 - 28, 2026", today), "closed")
        self.assertEqual(radar.page_status("Applications closed", today), "closed")
        self.assertEqual(radar.page_status("Register now", today), "unknown")

    def test_social_reposts_are_merged(self):
        self.assertTrue(radar.same_story(
            'AIM on X: "@Dell has opened registrations for its Agentic AI Buildathon, '
            'inviting developers, designers and dat"',
            'Analytics India Magazine on Facebook: "Dell Technologies has opened '
            'registrations for its Agentic AI Buildathon, inviting developers, desig"'))
        self.assertFalse(radar.same_story("Google AI hackathon", "Microsoft AI hackathon"))

    def test_same_story_from_two_outlets_is_sent_once(self):
        first = radar.judge(VOICE, CONFIG, date(2026, 11, 19))
        reprint = dict(first, url="https://www.tribuneindia.com/news/voice")
        self.assertEqual(len(radar.new_items([first, reprint], [])), 1)
        self.assertEqual(radar.new_items([reprint], [first]), [])


if __name__ == "__main__":
    unittest.main()
