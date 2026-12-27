import json
import sqlite3
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from backend import diagnostics as diag
from backend import store as d
from backend.analytics import analyze
from backend.auto import (
    Automatic,
    candidates,
    likers,
    matches_like,
    options,
    tweet_records,
)
from backend.service import Service
from pacing import Cooldown


class V5(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.enterContext(patch.object(diag, "DEBUG", self.path / "debug"))
        self.s = Service(self.path)
        self.c = self.s.c
        with self.c:
            self.c.execute("update settings set v='running' where k='task'")
        self.addCleanup(self.c.close)

    def test_fan_filters(self):
        from backend import main, roster

        with self.c:
            for n in range(101, 106):
                key = d.person(self.c, "person" + str(n), str(n))
                if n != 105:
                    d.follow(self.c, "followers", key, 1, "roster")
                if n >= 103:
                    d.follow(self.c, "following", key, int(n != 103), "roster")
        with patch.object(main, "s", self.s, create=True):

            def query(**kwargs):
                return json.loads(main.table(view="fans", **kwargs).body)

            self.assertEqual(query(following_state="unknown")["total"], 2)
            self.assertEqual(query(following_state="no")["total"], 1)
            with self.c:
                roster.put(self.c, "last", dict(followingFull=True, followersFull=True))
            result = query(fan_state="yes", following_state="no", offset=1, limit=1)
            self.assertEqual(result["total"], 3)
            self.assertEqual(result["totals"]["all"], 5)
            self.assertEqual(set(result["matchedKeys"]), {"101", "102", "103"})
            self.assertEqual([x["following"] for x in result["rows"]], [0])
            self.assertEqual(query(fan_state="no", following_state="yes")["total"], 1)
            choices = json.dumps({"following": ["否", "未知"], "group": ["未分类"]})
            for view in ("rank", "fans"):
                page = json.loads(
                    main.table(view=view, account_filters=choices, limit=1).body
                )
                self.assertEqual(page["total"], 3)
                self.assertEqual(len(page["rows"]), 1)
                self.assertEqual(page["facets"]["following"], {"否": 3, "是": 2})
                self.assertEqual(sum(page["facets"]["label"].values()), 3)
                label = page["rows"][0]["label"]
                exported = json.loads(
                    main.table(
                        view=view,
                        account_filters=json.dumps({"label": [label], "fan": ["是"]}),
                        limit=0,
                    ).body
                )
                self.assertEqual(len(exported["rows"]), 4)
            self.assertEqual(query(relation="past")["total"], 1)
            self.assertEqual(query(relation="mutual")["total"], 1)
            with self.c:
                d.follow(self.c, "followers", "104", 0, "x-confirmed")
                self.c.execute("update users set label='已移除粉丝' where k='103'")
            self.s.changed()
            self.assertEqual(
                set(query(relation="removed")["matchedKeys"]), {"103", "104"}
            )
            with self.c:
                roster.put(self.c, "last", {})
            self.assertEqual(query(following_state="unknown")["total"], 2)

    def test_candidates(self):
        from backend import main, service

        with self.c:
            for n in (101, 102):
                key = d.person(self.c, "person" + str(n), str(n))
                d.follow(self.c, "followers", key, int(n == 101), "roster")
                self.c.execute("update users set label='移除候选' where k=?", (key,))
        with patch.object(main, "s", self.s, create=True):
            result = json.loads(main.table(view="fans", relation="remove").body)
            self.assertEqual(result["totals"]["remove"], 1)
            self.assertEqual([x["k"] for x in result["rows"]], ["101"])
            self.assertEqual(json.loads(main.table(view="remove").body)["total"], 1)
        self.assertTrue(
            service.removal_candidate(
                dict(fan=1, group="日常推友", label="长期未观察到互动")
            )
        )

    def test_manual_favorites(self):
        from backend.auto import expected_page

        old = "https://x.com/" + d.ME + "/likes"
        self.assertTrue(expected_page("https://x.com/i/history/likes?src=profile", old))
        for bad in [
            "https://other.invalid/i/history/likes",
            "https://x.com/i/history",
            "https://x.com/sam/likes",
            "https://x.com/abc/status/12/likes",
        ]:
            self.assertFalse(expected_page(bad, old))
        with self.c:
            me = d.person(self.c, d.ME, "111")
            d.like(self.c, "502", me, "like.js")
        row = dict(page="favorites", type="tweet", author_handle="eva", tweet_id="502")
        for _ in range(2):
            self.s.sync(dict(page="home", records=[row, dict(row, tweet_id="503")]))
        self.assertEqual(
            [tuple(x) for x in self.c.execute("select i,u from tweets")],
            [("502", "@eva")],
        )
        self.assertEqual(self.c.execute("select count(*) from likes").fetchone()[0], 1)

    def test_new_given_like(self):
        from backend import main

        with self.c:
            me = d.person(self.c, d.ME, "111")
            d.like(self.c, "502", me, "like.js")
        row = dict(
            page="favorites",
            type="tweet",
            author_handle="eva",
            tweet_id="501",
            liked_by_me=True,
            created_at="2020-01-02",
        )
        for _ in range(2):
            self.s.sync(
                dict(
                    records=[
                        row,
                        dict(row, tweet_id="502"),
                        dict(row, tweet_id="503", liked_by_me=False),
                        dict(row, page="home", tweet_id="504"),
                    ]
                )
            )
        self.assertEqual(
            [
                tuple(x)
                for x in self.c.execute(
                    "select i,source,at from likes where b=? order by i", (me,)
                )
            ],
            [
                ("501", "my-like", None),
                ("502", "like.js", None),
                ("504", "my-like", None),
            ],
        )
        data = json.loads(
            main.like_list(
                self.c, "givenLikes", d.now()[:10], "", "", False, "", "", True, 0, 40
            ).body
        )
        self.assertEqual([r["i"] for r in data["rows"]], ["504", "501"])

    def test_fresh_posts(self):
        import time

        from backend import fresh, main

        i = str((int(time.time() * 1000) - 1288834974657 - 5000) << 22)
        row = dict(
            type="tweet", tweet_id=i, author_handle=d.ME, page="home", like_count=1
        )
        self.s.sync(dict(records=[row]))

        def listing(q=""):
            return main.like_list(
                self.c, "likedPosts", "", "", q, False, "", "", True, 0, 40
            )

        item = listing()["rows"][0]
        self.assertEqual(item["members"], [])
        self.assertEqual(item["knownLikes"], 0)
        self.assertEqual(item["created"], fresh.published(i))
        self.assertEqual(item["inferredTime"], 1)
        self.assertEqual(listing("bob")["total"], 0)
        self.assertEqual(fresh.claim(self.c), {"id": i, "count": 1})
        self.s.sync(dict(records=[row]))
        self.assertIsNone(fresh.claim(self.c))
        like = dict(type="likes", tweet_id=i, author_handle="bob", page="likes")
        self.s.sync(dict(records=[like, like]))
        self.assertEqual(listing("bob")["records"], 1)
        self.s.sync(dict(records=[dict(row, like_count=2)]))
        self.assertEqual(fresh.claim(self.c)["count"], 2)
        self.s.sync(dict(records=[dict(like, author_handle="sam")]))
        with self.c:
            self.c.execute(
                "update settings set v=json_set(v,'$.next',0) where k glob 'fresh:*'"
            )
        self.assertIsNone(fresh.claim(self.c))
        self.assertEqual(listing()["rows"][0]["captured"], 2)
        with self.c:
            self.c.execute("update tweets set created=null,missing=null")
        fresh.backfill(self.c)
        self.assertEqual(listing()["rows"][0]["created"], fresh.published(i))
        self.assertIsNone(fresh.published("1234"))

    def test_notification_before_new_reply(self):
        with self.c:
            me = d.person(self.c, d.ME, "111")
        self.post(20, "other")
        row = dict(
            page="notifications",
            type="likes",
            author_handle="sam",
            notification_owner=d.ME,
            notification_reply=True,
            tweet_id="10",
        )
        for _ in range(2):
            self.assertTrue(
                self.s.sync(
                    dict(
                        page="home",
                        records=[
                            row,
                            dict(row, tweet_id="20"),
                            dict(row, tweet_id="30", notification_owner="other"),
                        ],
                    )
                )["ack"]
            )
        self.assertEqual(
            tuple(
                self.c.execute(
                    "select u,kind,parent from tweets where i='10'"
                ).fetchone()
            ),
            (me, "reply", None),
        )
        self.assertEqual(
            [tuple(r) for r in self.c.execute("select i,b,at,source from likes")],
            [("10", "@sam", None, "notification")],
        )
        self.assertTrue(
            any(e["action"] == "partial" for e in analyze(self.c)["events"])
        )
        self.post(10, d.ME, 20, reply_target="other", created_at=d.now())
        self.assertEqual(
            tuple(
                self.c.execute(
                    "select parent,conflict from tweets where i='10'"
                ).fetchone()
            ),
            ("20", 0),
        )

    def test_roster_increment(self):
        from backend import roster

        c = self.c
        stats = dict(conflicts=0, images=0, names=0, followersNew=0)
        d.person(c, num="12")
        d.person(c, "alpha")
        d.follow(c, "followers", "12", 1, "archive")
        d.follow(c, "followers", "@alpha", 1, "extension")
        c.execute("update users set note='keep' where k='@alpha'")
        rows = [
            dict(
                id="12",
                handle="alpha",
                name="A",
                image="data:image/webp;base64,AAAA",
                avatar="https://pbs.twimg.com/profile_images/123/a.jpg",
            ),
            dict(id="13", handle="beta", name="B"),
        ]
        roster.merge(c, "followers", rows, stats)
        self.assertEqual(stats["followersNew"], 1)
        self.assertEqual(
            c.execute("select note from users where k='12'").fetchone()[0], "keep"
        )
        self.assertEqual(c.execute("select count(*) from followers").fetchone()[0], 2)
        old = c.total_changes
        roster.merge(c, "followers", [dict(id="13", handle="beta", name="B")], stats)
        self.assertEqual(c.total_changes, old)
        self.assertEqual(
            c.execute("select count(*) from user_avatars").fetchone()[0], 1
        )

    def test_roster_incomplete_and_complete(self):
        from backend.roster import reconcile

        c = self.c
        for k in ("1", "2"):
            d.person(c, num=k)
            d.follow(c, "followers", k, 1, "file")
        c.execute("update follows set at='2025-01-01'")
        when = "2026-01-01"
        for start, end, ended in [
            (None, None, True),
            (1, 2, True),
            (2, 2, True),
            (1, 1, False),
        ]:
            self.assertFalse(reconcile(c, "followers", {"1"}, start, end, ended, when))
        self.assertEqual(c.execute("select count(*) from followers").fetchone()[0], 2)
        self.assertTrue(reconcile(c, "followers", {"1"}, 1, 1, True, when))
        self.assertTrue(reconcile(c, "followers", {"1"}, 1, 1, True, when))
        self.assertEqual(
            c.execute("select count(*) from follow_history where active=0").fetchone()[
                0
            ],
            1,
        )

    def test_roster_daily(self):
        from unittest.mock import Mock

        from backend import roster

        m = Mock()
        self.assertFalse(roster.schedule(self.s, m))
        roster.put(self.c, "daily", True)
        m.start.return_value = False
        self.assertFalse(roster.schedule(self.s, m))
        m.start.return_value = True
        self.assertTrue(roster.schedule(self.s, m))
        self.assertFalse(roster.schedule(self.s, m))
        self.assertEqual(m.start.call_count, 2)

    def test_review_selection_group_and_revalidation(self):
        from backend import social

        with self.c:
            for h, k in [
                ("alpha", "121"),
                ("beta", "122"),
                ("gamma", "123"),
                (d.ME, "124"),
                ("delta", "125"),
            ]:
                d.person(self.c, h, k)
                d.follow(self.c, "following", k, int(k != "123"), "test")
            d.follow(self.c, "followers", "121", 1, "test")
            self.c.execute("update users set label='trial' where k<>'125'")
        self.assertEqual(
            social.preview(self.c, ["121", "121", "123", "124", "missing"])["skipped"],
            3,
        )
        p = social.preview(self.c, group="trial")
        self.assertEqual([x["number"] for x in p["rows"]], ["121", "122"])
        self.assertEqual(p["rows"][0]["mutual"], 1)
        for bad in (
            dict(items=p["rows"]),
            dict(confirmed=True, items=[]),
            dict(confirmed=True, items=[dict(p["rows"][0], number="122")]),
        ):
            with self.assertRaises(ValueError):
                social.review(self.c, bad)
        body = dict(confirmed=True, items=p["rows"])
        opts = social.review(self.c, body)
        self.c.execute("update users set label='keep' where k='121'")
        with self.assertRaises(ValueError):
            social.review(self.c, body)
        ctx = Mock()
        ctx.new_page.return_value.is_closed.return_value = False
        with (
            patch.object(social, "prepare", return_value="cancelled") as prepare,
            patch.dict(diag.state),
        ):
            social.run_review(ctx, opts, self.s, threading.Event())
            self.assertEqual(prepare.call_count, 1)
            self.assertEqual(prepare.call_args.args[1]["number"], "122")
            self.assertEqual(diag.state["unfollowReview"]["skipped"], 2)
            ctx.new_page.return_value.close.assert_called_once()
        self.assertEqual(
            self.c.execute(
                "select sum(active) from follows where kind='following'"
            ).fetchone()[0],
            4,
        )

    def test_review_interrupt_and_stop(self):
        from backend import social

        with self.c:
            for k in ("211", "212", "213"):
                d.person(self.c, "user" + k, k)
                d.follow(self.c, "following", k, 1, "test")
        opts = social.review(
            self.c,
            dict(
                confirmed=True,
                items=social.preview(self.c, ["211", "212", "213"])["rows"],
            ),
        )
        stop = threading.Event()
        with (
            patch.dict(diag.state),
            patch.object(
                social, "prepare", side_effect=["confirmed", "unverified"]
            ) as prepare,
        ):
            social.run_review(Mock(), opts, self.s, stop)
            self.assertEqual(prepare.call_count, 2)
            self.assertEqual(
                diag.state["unfollowReview"],
                dict(
                    phase="interrupted",
                    confirmed=1,
                    skipped=0,
                    total=3,
                    action="unfollow",
                ),
            )
            stop.set()
            social.run_review(Mock(), opts, self.s, stop)
            self.assertEqual(prepare.call_count, 2)
            self.assertEqual(diag.state["unfollowReview"]["phase"], "stopped")

    def test_removal_success(self):
        from backend.social import removal_success

        self.assertTrue(removal_success("你已将 @alpha 从你的关注者中移除。", "alpha"))
        self.assertTrue(removal_success("@alpha was removed as a follower", "alpha"))
        self.assertFalse(removal_success("已移除其他内容", "alpha"))
        self.assertFalse(
            removal_success("@alpha was not removed as a follower", "alpha")
        )
        self.assertFalse(
            removal_success("@beta was removed from your followers", "alpha")
        )

    def test_relation_consent_and_cap(self):
        from backend import social

        with self.c:
            for k in ("211", "212", "213"):
                d.person(self.c, "user" + k, k)
                d.follow(self.c, "followers", k, 1, "test")
            d.follow(self.c, "following", "211", 1, "test")
            d.follow(self.c, "followers", "213", 0, "x-confirmed")
        self.assertEqual(social.today(self.c, "followers"), 1)
        self.assertEqual(social.today(self.c, "following"), 0)
        p = social.issue(
            self.s, social.preview(self.c, ["211", "212"], action="removeFollower")
        )
        self.assertEqual([x["mutual"] for x in p["rows"]], [1, 0])
        body = dict(
            confirmed=True,
            automatic=True,
            acceptedRisk=True,
            ticket=p["ticket"],
            action=p["action"],
            keys=["212"],
            dailyLimit=1,
        )
        for change in (
            dict(acceptedRisk=False),
            dict(keys=["213"]),
            dict(action="unfollow"),
            dict(dailyLimit=-1),
            dict(ticket="old"),
        ):
            with self.assertRaises(ValueError):
                social.consume(self.s, body | change)
        opts = social.consume(self.s, body)
        self.assertTrue(opts["automatic"])
        self.assertEqual(opts["items"][0]["kind"], "followers")
        with self.assertRaises(ValueError):
            social.consume(self.s, body)
        ctx = Mock()
        with patch.dict(diag.state):
            social.run_review(ctx, opts, self.s, threading.Event())
            self.assertEqual(diag.state["unfollowReview"]["phase"], "limit")
        ctx.new_page.assert_not_called()

    def test_profiles_and_social(self):
        from backend import social

        c = self.c
        d.person(c, num="777")
        d.follow(c, "followers", "777", 1, "fixture")
        data = [
            dict(
                tweet=dict(
                    entities=dict(
                        user_mentions=[
                            dict(id_str="777", screen_name="sam", name="Sam")
                        ]
                    )
                )
            )
        ]
        self.assertEqual(d.enrich_mentions(c, data), 1)
        self.assertEqual(d.enrich_mentions(c, data), 0)
        self.assertEqual(
            c.execute("select name from users where k='777'").fetchone()[0], "Sam"
        )
        for action, confirmed in [
            ("removeFollower", False),
            ("unfollow", True),
            ("invalid", True),
        ]:
            with self.assertRaises(ValueError):
                social.target(c, action, "777", confirmed)
        self.assertEqual(
            social.target(c, "removeFollower", "777", True)["handle"], "sam"
        )
        self.assertEqual(
            c.execute("select active from follows where k='777'").fetchone()[0], 1
        )

    def post(self, i, u, p=None, **kw):
        with self.c:
            d.post(
                self.c,
                dict(tweet_id=str(i), author_handle=u, parent_tweet_id=p, **kw),
                "fixture",
            )

    def test_post_views_and_direct_replies(self):
        from backend import main

        self.post(1, d.ME, root=True, created_at="2026-01-01")
        self.post(2, "sam", "1", reply_target=d.ME, created_at="2026-01-02")
        self.post(3, d.ME, "2", reply_target="sam", created_at="2026-01-03")
        self.post(4, "other", root=True, created_at="2026-01-04")
        with self.c:
            d.like(self.c, "1", d.person(self.c, "reader"), "fixture")
        with patch.object(main, "s", self.s, create=True):

            def ids(view, **kwargs):
                return {
                    r["i"]
                    for r in json.loads(main.table(view=view, **kwargs).body)["rows"]
                }

            self.assertEqual(ids("others"), {"2", "4"})
            self.assertEqual(ids("others", limit=0, q="sam"), {"2"})
            self.assertEqual(ids("main"), {"1"})
            self.assertEqual(ids("comments"), {"3"})
            self.assertEqual(ids("chains"), {"2"})
            detail = main.detail(i="1")
            self.assertEqual([x["i"] for x in detail["directReplies"]], ["2"])
            self.assertIn(detail["likes"][0]["b"], detail["users"])
            self.assertEqual(main.detail(i="1", end="2026-01-01")["directReplies"], [])

    def test_conversations(self):
        from backend import main

        self.post(1, d.ME, root=True, created_at="2026-01-01")
        for i in range(2, 7):
            self.post(
                i, "sam" if i % 2 == 0 else d.ME, str(i - 1), created_at=f"2026-01-0{i}"
            )
        self.post(7, d.ME, "2")
        self.post(8, "sam", root=True)
        self.post(9, d.ME, "8", created_at="2026-02-01")
        self.post(10, "sam", "9", reply_count=2)
        self.post(11, "other", "10")
        self.post(12, d.ME, "11")
        self.post(13, "other", "999", reply_target=d.ME)
        self.post(14, d.ME, "13")
        self.post(15, "other", "14")
        self.post(16, d.ME, "15", conflict=True)
        with patch.object(main, "s", self.s, create=True):

            def query(**kwargs):
                return main.table(view="conversations", **kwargs)

            data = query()
            self.assertEqual(data["starts"], {"me": 1, "other": 1, "unknown": 1})
            self.assertEqual(data["total"], 4)
            self.assertEqual(query(min_rounds=0)["total"], 5)
            self.assertEqual(
                query(starter="me", pending="me")["rows"][0]["lastPost"], "10"
            )
            self.assertTrue(query(starter="me")["rows"][0]["gap"])
            self.assertEqual(query(starter="other", pending="other")["total"], 1)
            self.assertEqual(query(q="@sam", limit=1)["total"], 3)
            self.assertEqual(query(starter="unknown")["rows"][0]["lastPost"], "15")
            data = query(start="2026-01-02", end="2026-01-02", min_rounds=2, limit=0)
            self.assertEqual(data["total"], 1)
            row = data["rows"][0]
            self.assertEqual(
                (row["rounds"], row["replyCount"], row["pending"]), (2, 5, "me")
            )
            self.assertEqual([x["i"] for x in row["path"]], list("123456"))

    def test_web_skip_known_counts(self):
        self.post(1, d.ME, root=True, like_count=1, reply_count=1, created_at=d.now())
        self.post(2, "sam", 1, reply_target=d.ME)
        d.like(self.c, "1", d.person(self.c, "sam"), "other")
        self.assertEqual(candidates(self.c, "all", 7, 6), [])
        self.post(1, d.ME, reply_count=2)
        self.assertEqual(candidates(self.c, "all", 7, 6), [("detail", "1", 2)])

    def test_batch_options(self):
        self.assertEqual(options({"limit": "357"})["limit"], 357)
        self.assertEqual(options({})["parallel"], 1)
        for key, value in [
            ("limit", -1),
            ("limit", 10000000000),
            ("limit", 2.5),
            ("limit", ""),
            ("days", 3651),
            ("parallel", 4),
        ]:
            with self.assertRaises(ValueError):
                options({key: value})

    def test_account_detail_candidates(self):
        from backend.auto import account_details

        for bad in ("", "@", "@home", "chat", "a/b", d.ME):
            with self.assertRaises(ValueError):
                options(dict(mode="account", handle=bad))
        opts = options(dict(mode="account", handle="@Alex", limit=0, rounds=1))
        self.assertEqual(opts["handle"], "alex")
        self.post(10, "alex", root=True, reply_count=1, created_at="2026-10-01")
        self.post(11, "bob", "10", created_at="2026-11-01")
        self.post(12, "alex", "11", reply_count=0, created_at="2026-11-02")
        self.post(13, "alex", "999", reply_count=0, created_at="2026-11-02")
        self.post(14, "alex", "11", conflict=True)
        self.post(15, "bob", "12", reply_target="third")
        self.post(16, "alex", reply_target="bob")
        self.assertEqual(
            [x[1] for x in account_details(self.c, opts | dict(start="2026-11-01"))],
            ["13"],
        )

    def test_account_collect_then_expand(self):
        opts = options(dict(mode="account", handle="alex", rounds=1, limit=1))
        run = Automatic(self.s, threading.Event(), opts)
        page = Mock()

        def nav(url, **kw):
            page.url = url
            return Mock(status=200, url=url)

        page.goto.side_effect = nav
        snap = dict(login=False, challenge=False, evidence=[("profile", d.ME)])

        def frame(i, h, **kw):
            return dict(
                rows=[dict(type="tweet", tweet_id=i, author_handle=h, **kw)],
                moved=False,
            )

        a = frame("10", "alex", reply_count=0, conversation_id="10")
        b = frame("11", "alex", parent_tweet_id="9", reply_count=0, liked_by_me=True)
        detail = dict(
            rows=b["rows"] + frame("9", "bob", root=True)["rows"], moved=False
        )
        page.evaluate.side_effect = [snap, a, snap, b] + [None, snap, detail] * 3
        with patch("backend.auto.OLD", self.path), patch.object(run, "wait"):
            run.run(page)
        self.assertEqual(run.progress["state"], "finished")
        self.assertEqual(run.progress["processed"], 3)
        self.assertEqual(
            [x.args[0] for x in page.goto.call_args_list],
            [
                "https://x.com/alex",
                "https://x.com/alex/with_replies",
                "https://x.com/alex/status/11",
            ],
        )
        self.assertEqual(
            self.c.execute("select count(*) from likes where i='11'").fetchone()[0], 1
        )
        self.assertEqual(self.c.execute("select count(*) from tweets").fetchone()[0], 3)

    def test_detail_blank_timeout_continue(self):
        from backend.auto import NavigationTimeout

        for i in range(10, 14):
            self.post(i, d.ME, reply_count=1)
        run = Automatic(self.s, threading.Event(), options(dict(mode="detail", days=0)))
        page = Mock()

        def nav(url, **kw):
            page.url = url
            if url.endswith("/13"):
                raise NavigationTimeout("timeout")
            return Mock(status=200, url=url)

        page.goto.side_effect = nav
        snap = dict(login=False, challenge=False, evidence=[("profile", d.ME)])
        page.evaluate.side_effect = [None, snap, dict(rows=[], moved=False)] * 8 + [
            None,
            snap,
            dict(
                rows=[
                    dict(type="tweet", tweet_id="10", author_handle=d.ME, reply_count=0)
                ],
                moved=False,
            ),
        ] * 3
        with patch("backend.auto.OLD", self.path), patch.object(run, "wait"):
            run.run(page)
        self.assertEqual(run.progress["state"], "finished")
        self.assertEqual(
            (run.progress["processed"], run.progress["timeout"], run.progress["blank"]),
            (4, 1, 2),
        )
        self.assertEqual(
            self.c.execute("select replies from tweets where i='13'").fetchone()[0], 1
        )
        self.assertEqual(
            self.c.execute("select replies from tweets where i='10'").fetchone()[0], 0
        )
        self.assertFalse(candidates(self.c, "detail", 0, 6))

    def test_whole_web_queue(self):
        for limit in (0, 501, 50000):
            self.assertEqual(options(dict(limit=limit))["limit"], limit)
        with self.c:
            for n in range(1, 505):
                d.post(
                    self.c,
                    dict(
                        tweet_id=str(n),
                        author_handle=d.ME,
                        like_count=2,
                        reply_count=1,
                        parent_tweet_id=str(10000 + n),
                        reply_target="sam",
                        created_at="2026-01-03",
                    ),
                    "fixture",
                )
        for mode in ("parents", "likes", "detail", "context"):
            self.assertEqual(len(candidates(self.c, mode, 0, 0)), 504)
            self.assertEqual(len(candidates(self.c, mode, 0, 501)), 501)
            self.assertEqual(candidates(self.c, mode, 0, 0, start="2026-01-04"), [])
        jobs = candidates(self.c, "all", 0, 0)
        self.assertEqual(len(jobs), 1008)
        self.assertEqual(jobs, candidates(self.c, "all", 0, 9999999999))
        self.assertEqual(jobs[:501], candidates(self.c, "all", 0, 501))
        self.assertEqual(len(candidates(self.c, "profiles", 0, 0)), 1)
        run = Automatic(
            self.s, threading.Event(), options(dict(mode="likes", limit=0, days=0))
        )

        def scan(*args):
            yield 1
            return 2

        with (
            patch.object(run, "scan", scan),
            patch.object(run, "wait"),
            patch.object(run, "publish"),
        ):
            run.run(None)
        self.assertEqual(run.progress["processed"], 504)
        self.assertEqual(candidates(self.c, "likes", 0, 0), [])

    def test_unlimited_favorites_stops_when_stuck(self):
        self.post(1, d.ME)
        page = Mock(url="https://x.com/i/history/likes")
        snap = dict(login=False, challenge=False, evidence=[("profile", d.ME)])
        frame = dict(
            rows=[dict(type="tweet", tweet_id="123", author_handle="sam")],
            moved=True,
            position=10,
        )
        page.evaluate.side_effect = [snap, frame] * 6
        run = Automatic(
            self.s, threading.Event(), options(dict(mode="favorites", rounds=0))
        )
        with patch("backend.auto.OLD", self.path), patch.object(run, "wait"):
            run.run(page)
        self.assertEqual(run.progress["state"], "finished")
        self.assertEqual(run.progress["round"], 5)

    def test_missing_post_does_not_stop_parallel_batch(self):
        for i in (1, 2, 3):
            self.post(i, d.ME, like_count=2)
        page = Mock()
        extra = page.context.new_page.return_value

        def navigate(tab, status):
            def go(url, **kwargs):
                tab.url = url
                return Mock(status=status, url=url)

            return go

        page.goto.side_effect = navigate(page, 404)
        extra.goto.side_effect = navigate(extra, 200)
        extra.evaluate.side_effect = ["POST_MISSING", "AUTH_REQUIRED"]
        run = Automatic(
            self.s, threading.Event(), options(dict(mode="likes", days=0, parallel=2))
        )
        with patch("backend.auto.OLD", self.path), patch.object(run, "wait"):
            run.run(page)
        self.assertEqual(run.progress["not_found"], 3)
        self.assertEqual(run.progress["state"], "finished")
        self.assertEqual(candidates(self.c, "likes", 0, 0), [])
        self.c.execute(
            "update collection_progress set at='2000-01-01' where mode='likes'"
        )
        self.assertEqual(len(candidates(self.c, "likes", 0, 0)), 3)
        run = Automatic(
            self.s, threading.Event(), options(dict(mode="likes", days=0, parallel=2))
        )
        with patch("backend.auto.OLD", self.path), patch.object(run, "wait"):
            run.run(page)
        self.assertEqual(run.progress["state"], "AUTH_REQUIRED")
        self.assertEqual(run.progress["processed"], 1)

    def test_likes_return_to_post_skips_with_verified_account(self):
        for i in (1, 2, 3):
            self.post(i, d.ME, like_count=2)
        page = Mock()

        def navigate(url, **kwargs):
            page.url = url.removesuffix("/likes")
            return Mock(status=200, url=page.url)

        page.goto.side_effect = navigate
        snap = dict(login=False, challenge=False, evidence=[("profile", d.ME)])
        page.evaluate.side_effect = (
            [None] * 4
            + [snap]
            + ["POST_MISSING"]
            + [None] * 4
            + [dict(snap, login=True)]
        )
        run = Automatic(
            self.s, threading.Event(), options(dict(mode="likes", days=0, parallel=1))
        )
        with patch("backend.auto.OLD", self.path), patch.object(run, "wait"):
            run.run(page)
        self.assertEqual(run.progress["not_found"], 2)
        self.assertEqual(run.progress["state"], "AUTH_REQUIRED")
        self.assertEqual(len(candidates(self.c, "likes", 0, 0)), 1)

    def test_tab_groups(self):
        jobs = [
            ("feed", "profile", None),
            ("detail", "1", 1),
            ("likes", "2", 2),
            ("detail", "3", 1),
        ]
        for block in (False, True):
            self.post(2, d.ME, like_count=3 if block else 2)
            events = []
            page = Mock()
            extra = page.context.new_page.return_value
            run = Automatic(self.s, threading.Event(), options(dict(parallel=2)))

            def scan(worker, tab, kind, i):
                events.append(i)
                try:
                    if block and tab is extra:
                        worker.blocked = "SERVER_HTTP_429"
                    yield 10
                    events.append("done" + i)
                    return 1
                finally:
                    events.append("close" + i)

            with (
                patch("backend.auto.candidates", return_value=jobs[1:]),
                patch.object(Automatic, "scan", scan),
            ):
                run.run(page)
            self.assertEqual(
                events[:5], ["profile", "doneprofile", "closeprofile", "1", "2"]
            )
            self.assertIn("close2", events)
            self.assertIn("close1", events)
            self.assertEqual(run.progress["processed"], 1 if block else 4)
            self.assertEqual(
                run.progress["state"], "SERVER_HTTP_429" if block else "finished"
            )
            extra.close.assert_called_once()
            page.close.assert_not_called()

    def test_queue_and_pause(self):
        self.post(1, d.ME, root=True, like_count=5, reply_count=1, created_at=d.now())
        self.post(2, d.ME, root=True, like_count=0, created_at=d.now())
        self.assertEqual(candidates(self.c, "likes", 7, 6), [("likes", "1", 5)])
        run = Automatic(self.s, threading.Event(), options(dict(mode="likes")))

        def scan(*args):
            yield 1
            return 3

        with patch.object(run, "scan", scan), patch.object(run, "wait"):
            run.run(None)
        self.assertEqual(candidates(self.c, "likes", 7, 6), [])
        self.post(1, d.ME, like_count=6)
        self.assertEqual(len(candidates(self.c, "likes", 7, 6)), 1)
        with self.c:
            self.c.execute("update settings set v='paused' where k='task'")
        run.run(None)
        self.assertEqual(run.progress["state"], "paused")

    def test_structured(self):
        data = dict(
            data=dict(
                entries=[
                    dict(
                        entryId="user-22",
                        content=dict(
                            itemContent=dict(
                                user_results=dict(
                                    result=dict(
                                        rest_id="22", core=dict(screen_name="BOB")
                                    )
                                )
                            )
                        ),
                    )
                ]
            )
        )
        self.assertTrue(
            matches_like(
                "https://x.com/path/Favoriters?variables=%7B%22tweetId%22%3A%223%22%7D",
                "3",
            )
        )
        self.assertFalse(matches_like("https://x.com/path/Favoriters", "3"))
        row = list(likers(data, "3"))[0]
        self.assertEqual(row["author_handle"], "bob")
        data["data"]["entries"][0]["entryId"] = "suggested-22"
        self.assertFalse(list(likers(data, "3")))
        self.post(3, d.ME, root=True)
        obj = dict(
            legacy=dict(
                id_str="4",
                created_at="2026-03-04",
                in_reply_to_status_id_str="3",
                conversation_id_str="3",
            ),
            core=dict(user_results=dict(result=dict(core=dict(screen_name="bob")))),
        )
        for _ in range(2):
            self.s.sync(
                dict(page="status", records=[row, *tweet_records(obj)]), "automatic"
            )
        a = analyze(self.c)
        self.assertEqual({e["action"] for e in a["events"]}, {"main", "onRoot"})
        self.assertEqual(len(a["events"]), 2)

    def test_relevant_limit(self):
        run = Automatic(self.s, threading.Event(), options({}))
        run.scope = "likes"
        run.cool = Cooldown(self.path, scope="likes")
        res = SimpleNamespace(
            url="https://x.com/graphql/NotificationsAll",
            status=429,
            headers={},
            request=SimpleNamespace(resource_type="xhr"),
        )
        run.received(res)
        self.assertIsNone(run.blocked)
        res.url = "https://x.com/graphql/Favoriters"
        run.received(res)
        self.assertEqual(run.blocked, "SERVER_HTTP_429")
        self.assertEqual(analyze(self.c)["events"], [])

    def test_rendered_parent_over_hint(self):
        self.post(10, "bob", root=True)
        with self.c:
            for i, src in [("20", "extension"), ("21", "tweets.js")]:
                d.post(
                    self.c,
                    dict(tweet_id=i, author_handle=d.ME, reply_target="alice"),
                    src,
                )
                d.post(
                    self.c,
                    dict(
                        tweet_id=i,
                        author_handle=d.ME,
                        parent_tweet_id="10",
                        parent_evidence="rendered.reply_to_results",
                    ),
                    "automatic",
                )
        posts = {x["i"]: x for x in analyze(self.c)["posts"]}
        self.assertEqual(posts["20"]["target"], "@bob")
        self.assertEqual(posts["21"]["status"], "CONFLICT")
        self.assertEqual(
            self.c.execute("select target from tweets where i='20'").fetchone()[0],
            "@alice",
        )

    def test_migration(self):
        p = self.path / "old.sqlite"
        c = sqlite3.connect(p)
        c.execute("create table posts(i text primary key,data text)")
        c.execute(
            "insert into posts values(?,?)",
            ("1", json.dumps(dict(u=d.ME, root=True, likes=["A", "a"]))),
        )
        c.commit()
        c.close()
        before = p.read_bytes()
        self.assertEqual(d.load(self.c, p, self.path)["after"]["likes"], 1)
        self.assertTrue(d.load(self.c, p, self.path)["duplicate"])
        self.assertEqual(before, p.read_bytes())
        b = d.backup(self.c, self.path)
        self.post(2, "bob")
        d.restore(self.c, self.path, b.name)
        self.assertEqual(d.counts(self.c)["tweets"], 1)

    def test_network_directions(self):
        from backend import main

        self.post(1, d.ME, root=True, created_at="2026-01-01")
        self.post(2, "sam", "1", reply_target=d.ME, created_at="2026-01-02")
        self.post(3, d.ME, "2", reply_target="sam", created_at="2026-01-03")
        self.post(4, "author", root=True, created_at="2026-01-04")
        with self.c:
            d.like(self.c, "1", d.person(self.c, "reader"), "fixture")
            d.like(self.c, "4", d.person(self.c, d.ME), "fixture")
            d.like(self.c, "1", d.person(self.c, "sam"), "fixture")
        with patch.object(main, "s", self.s, create=True):

            def graph(direction, **kwargs):
                return json.loads(
                    main.table(view="network", direction=direction, **kwargs).body
                )

            for metric in ("score", "total"):
                incoming = graph("in", sort=metric)
                outgoing = graph("out", sort=metric)
                self.assertEqual(
                    {x["k"] for x in incoming["rows"]}, {"@sam", "@reader"}
                )
                self.assertEqual(
                    {x["k"] for x in outgoing["rows"]}, {"@sam", "@author"}
                )
                self.assertEqual(incoming["rows"][0][metric], incoming["peak"])
                self.assertEqual(graph("both", sort=metric)["total"], 1)
            row = graph("both")["rows"][0]
            self.assertEqual((row["outTotal"], row["inTotal"], row["total"]), (1, 2, 3))
            self.assertAlmostEqual(row["score"], row["outScore"] + row["inScore"])
            self.assertEqual(graph("both", end="2026-01-02")["total"], 0)
            self.assertEqual(
                graph("out", q="author")["rows"][0]["score"],
                graph("in", q="reader")["rows"][0]["score"],
            )

    def test_local_note_follows_id(self):
        from backend import main

        with self.c:
            key = d.person(self.c, "prior")
            d.person(self.c, None, "771")
            self.c.execute(
                "update users set label='核心推友', note='数字备注' where k='771'"
            )
        with patch.object(main, "s", self.s, create=True):
            main.action(dict(op="group", keys=[key], note="初次相识"))
            with self.c:
                d.person(self.c, "prior", "771")
                d.person(self.c, "renamed", "771", "New name")
            self.s.changed()
            found = json.loads(main.table(view="fans", q="初次相识").body)["rows"]
            self.assertEqual(len(found), 1)
            self.assertEqual(
                (found[0]["handle"], found[0]["note"], found[0]["group"]),
                ("renamed", "数字备注\n初次相识", "核心推友"),
            )
            main.action(dict(op="group", keys=["771"], note=""))
            self.assertEqual(
                self.c.execute("select note from users where k='771'").fetchone()[0], ""
            )

    def test_archive_automatically_matches_likes(self):
        from backend import main

        folder = self.path / "example"
        folder.mkdir()
        for key, data in [
            ("account", {"accountId": "71", "username": d.ME}),
            (
                "tweets",
                {
                    "id_str": "75",
                    "in_reply_to_user_id_str": "72",
                    "in_reply_to_status_id_str": "74",
                },
            ),
            ("like", {"tweetId": "74"}),
        ]:
            (folder / (key + ".js")).write_text(
                json.dumps([{key.rstrip("s"): data}]), "utf8"
            )
        with (
            patch.object(main, "s", self.s, create=True),
            patch.object(
                main, "paid", SimpleNamespace(busy=lambda: False), create=True
            ),
        ):
            for expected in [1, 0]:
                result = main.action(dict(op="import", path=str(folder.resolve())))
                self.assertEqual(result[-1]["本地匹配点赞作者"], expected)
                self.assertEqual(
                    self.c.execute("select u from tweets where i='74'").fetchone()[0],
                    "72",
                )

    def test_graph(self):
        for i, u, p in [
            (1, d.ME, None),
            (2, "a", 1),
            (3, d.ME, 2),
            (4, "a", None),
            (5, d.ME, 4),
            (6, "b", 5),
            (7, d.ME, 6),
        ]:
            self.post(i, u, p, root=not p)
        self.post(8, d.ME, 99, quoted_tweet_id="4")
        self.post(9, d.ME, quoted_tweet_id="4")
        a = analyze(self.c)
        r = {x["i"]: x for x in a["posts"]}
        self.assertEqual(
            (r["3"]["owner"], r["7"]["owner"], r["7"]["depth"], r["7"]["target"]),
            ("@" + d.ME, "@a", 3, "@b"),
        )
        self.assertIsNone(r["8"]["root"])
        self.assertFalse(r["9"]["reply"])
        self.post(99, "b", root=True)
        self.assertEqual(
            next(x for x in analyze(self.c)["posts"] if x["i"] == "8")["owner"], "@b"
        )
        stats = {u["k"]: u for u in a["rank"]}
        self.assertEqual(stats["@b"]["onComment"], 1)
        self.assertEqual(stats["@a"]["onRoot"], 1)
        self.assertAlmostEqual(
            stats["@a"]["score"], sum(stats["@a"]["parts"].values()), places=2
        )

    def test_pairs(self):
        for i in [1, 3]:
            self.post(i, "a", root=True)
            self.post(
                i + 1,
                d.ME,
                i,
                created_at="2026-01-0" + str(i // 2 + 1),
                likers=["b", "B"],
            )
        a = analyze(self.c)
        x = a["pairs"][0]
        self.assertEqual(
            (x["n"], x["threads"], x["streak"], x["coverage"]), (2, 2, 2, 1)
        )
        self.assertIsNone(next(u for u in a["rank"] if u["k"] == "@b")["last"])

    def test_pause_only_selected_job(self):
        from backend.auto import Automatic, Halt
        from backend.monitor import Monitor

        m = Monitor(None)
        m.request = {"roster": True}
        self.assertFalse(m.pause_job("automatic"))
        self.assertTrue(m.pause_job("roster"))
        with self.assertRaisesRegex(Halt, "paused"):
            Automatic(None, m.done, m.request).guard()
        m.request = None
        m.active_options = {"mode": "likes"}
        self.assertTrue(m.pause_job("automatic"))
        self.assertFalse(m.done.is_set())
        m.active_options = {"social": "review"}
        self.assertFalse(m.pause_job("automatic"))

    def test_archive_only(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            old = folder / "old.json"
            old.write_text("[]")
            for path in (old, folder):
                with self.assertRaisesRegex(ValueError, "X 存档"):
                    d.load(None, path, archive_only=True)

    def test_archive(self):
        for name, rows in [
            ("account", [dict(account=dict(username=d.ME, accountId="66"))]),
            (
                "tweets-part1",
                [
                    dict(
                        tweet=dict(
                            id_str="6",
                            quoted_status_id_str="5",
                            created_at="Wed Dec 23 10:00:00 +0000 2026",
                        )
                    )
                ],
            ),
            ("like", [dict(like=dict(tweetId="7"))]),
            ("follower", [dict(follower=dict(accountId="23"))]),
            ("following", [dict(following=dict(accountId="24"))]),
            ("profile", [dict(profile={})]),
        ]:
            p = self.path / (name + ".js")
            p.write_text(
                "window.YTD."
                + name.split("-")[0]
                + ".part0 = "
                + json.dumps(rows)
                + ";"
            )
            d.load(self.c, p, self.path)
        self.post(7, "a")
        a = analyze(self.c)
        self.assertEqual(a["me"], "66")
        self.assertEqual(a["users"]["23"]["fan"], 1)
        self.assertEqual(a["users"]["24"]["following"], 1)
        self.assertEqual(a["events"][0]["action"], "given")

    def test_snapshot(self):
        with self.c:
            k = d.person(self.c, "before", "123")
            d.snapshot(self.c, "followers", [k], False, "a")
            d.snapshot(self.c, "followers", [], False, "b")
            self.assertEqual(
                d.person(self.c, "after", "123"), d.person(self.c, "before")
            )
            self.assertEqual(
                self.c.execute("select count(*) from followers").fetchone()[0], 1
            )
            d.snapshot(self.c, "followers", [], True, "c")
            self.assertEqual(
                self.c.execute("select count(*) from follow_history").fetchone()[0], 2
            )

    def test_batch(self):
        payload = dict(
            page="home",
            records=[
                dict(type="tweet", tweet_id="1", author_handle=d.ME),
                dict(type="likes", author_handle="alex", tweet_id="1"),
            ],
        )
        for _ in range(2):
            self.assertTrue(self.s.sync(payload)["ack"])
        with self.assertRaises(KeyboardInterrupt), self.c:
            d.post(self.c, dict(tweet_id="2"), "test")
            raise KeyboardInterrupt
        c = d.connect(self.path)
        try:
            self.assertEqual(d.counts(c)["likes"], 1)
            self.assertEqual(d.counts(c)["tweets"], 1)
            Cooldown(self.path, scope="feed").note({})
            Cooldown(self.path, scope="likes").check()
            with self.assertRaisesRegex(RuntimeError, "LOCAL_COOLDOWN"):
                Cooldown(self.path, scope="feed").check()
            self.assertEqual(len(analyze(c)["events"]), 1)
        finally:
            c.close()
