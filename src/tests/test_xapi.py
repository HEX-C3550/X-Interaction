import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import httpx

from backend import diagnostics, store
from backend.analytics import analyze
from backend.service import Service
from backend.xapi import PaidReads


class TestPaidReads(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(diagnostics, "DEBUG", Path(tmp.name) / "debug"))
        self.s = Service(Path(tmp.name))
        self.c = self.s.c
        with self.c:
            self.c.execute("update settings set v='running' where k='task'")
        self.addCleanup(self.c.close)
        self.job = PaidReads(self.s)
        self.calls = []
        self.pages = []

        def fetch(req):
            self.calls.append(req)
            self.assertEqual(req.url.host, "api.x.com")
            self.assertEqual(req.method, "GET")
            self.assertNotIn("expansions", req.url.params)
            self.assertNotIn("fakeToken123", str(req.url))
            code, page = self.pages.pop(0)
            return httpx.Response(code, json=page, headers=getattr(self, "headers", {}))

        client = httpx.Client
        self.enterContext(
            patch(
                "backend.xapi.httpx.Client",
                side_effect=lambda **opts: client(
                    transport=httpx.MockTransport(fetch), **opts
                ),
            )
        )
        with self.c:
            store.person(self.c, store.ME, "111")
            for i, n in [("101", None), ("102", 0)]:
                store.post(
                    self.c,
                    dict(
                        tweet_id=i,
                        author_id="111",
                        like_count=n,
                        root=True,
                        created_at="2024-01-02T00:00:00Z",
                    ),
                    "tweets.js",
                )
            self.c.execute(
                "insert into import_history values('a','account.js','{}','2024-02-01')"
            )

    def execute(self, plan, code, page):
        self.pages.append((code, page))
        self.job.start(plan["ticket"], True, "fakeToken123")
        self.job.thread.join(4)
        self.assertFalse(self.job.busy())
        self.assertNotIn("fakeToken123", repr(self.job.status))
        return self.job.status

    def test_shared_liker_completion(self):
        from backend import auto, fresh, liking_users, task_progress

        def count(n):
            with self.c:
                self.c.execute("update tweets set likes=? where i='101'", (n,))
                fresh.observed(self.c, "101")

        count(2)
        with self.c:
            liking_users.save(
                self.c, "111", "101", [dict(id="222", username="sam")], None, 2
            )
        self.assertEqual(auto.candidates(self.c, "likes", 0, 10), [])
        self.assertIsNone(fresh.claim(self.c))
        self.assertEqual(self.job.plan("likers", 10)["eligible"], 0)
        count(3)
        self.assertEqual(auto.candidates(self.c, "likes", 0, 10), [("likes", "101", 3)])
        plan = self.job.plan("likers", 10)
        self.assertEqual(plan["eligible"], 1)
        with self.c:
            for n in ("333", "444"):
                store.like(self.c, "101", store.person(self.c, None, n), "extension")
        self.execute(plan, 200, {})
        self.assertFalse(self.calls)
        self.assertEqual(self.job.plan("likers", 10, "101")["eligible"], 0)
        web = task_progress.summary(self.c, "tasks")["shared"]
        self.assertEqual(web, task_progress.summary(self.c, "paid")["shared"])
        self.assertEqual((web[1]["done"], web[1]["gap"]), (1, 0))
        count(4)
        self.assertIsNotNone(fresh.claim(self.c))
        self.assertEqual(self.job.plan("likers", 10)["eligible"], 1)

    def test_pending_cursor_and_concurrent_web(self):
        from backend import liking_users

        with self.c:
            self.c.execute("update tweets set likes=2 where i='101'")
            liking_users.save(
                self.c, "111", "101", [dict(id="222", username="sam")], "cursor", 2
            )
        plan = self.job.plan("likers", 10)
        self.assertEqual(plan["unfinished_posts"], 1)
        self.s.reserve_likers("101")
        self.execute(plan, 200, {})
        self.assertFalse(self.calls)
        self.s.release_likers("101")
        with self.c:
            store.like(self.c, "101", store.person(self.c, None, "333"), "extension")
        self.assertEqual(self.job.plan("likers", 10)["eligible"], 0)
        self.c.execute("update tweets set likes=3 where i='101'")
        self.assertEqual(liking_users.candidates(self.c, "111")[0][2], "restart")

    def test_shared_parent_cooldowns(self):
        from backend import parents

        with self.c:
            store.post(
                self.c,
                dict(
                    tweet_id="301",
                    author_id="111",
                    parent_tweet_id="202",
                    target_id="222",
                ),
                "fixture",
            )
            self.c.execute(
                "insert into collection_progress values('xapi','202',?,'unavailable',0,null)",
                (store.now(),),
            )
        self.assertEqual(parents.pending(self.c, "111", web=True), [])
        self.assertEqual(parents.pending(self.c, "111", include_blocked=True), ["202"])
        self.c.execute("update collection_progress set at='2020-01-01'")
        self.assertEqual(parents.pending(self.c, "111", web=True), ["202"])
        self.c.execute(
            "insert into collection_progress values('parents','202',?,'unresolved',0,null)",
            (store.now(),),
        )
        self.assertEqual(self.job.plan("parents", 10)["eligible"], 0)

    def test_intermediate_reply(self):
        from backend.auto import candidates

        store.post(
            self.c, dict(tweet_id="202", author_id="222", target_id="111"), "extension"
        )
        for i in ("301", "302"):
            store.post(
                self.c,
                dict(
                    tweet_id=i, author_id="111", parent_tweet_id="202", target_id="222"
                ),
                "tweets.js",
            )
        store.post(
            self.c,
            dict(
                tweet_id="303", author_id="111", parent_tweet_id="203", target_id="223"
            ),
            "tweets.js",
        )
        self.assertEqual(self.job.plan("parents", 100)["eligible"], 2)
        self.assertEqual(
            candidates(self.c, "parents", 0, 1), [("parents", "202", None)]
        )
        p = self.job.plan("bridges", 100)
        self.assertEqual(p["eligible"], 1)
        st = self.execute(
            p,
            200,
            dict(
                data=[
                    dict(
                        id="202",
                        author_id="222",
                        conversation_id="101",
                        in_reply_to_user_id="111",
                        referenced_tweets=[dict(type="replied_to", id="101")],
                    )
                ]
            ),
        )
        self.assertEqual(st["saved"], 1)
        self.assertEqual(self.calls[0].url.params["ids"], "202")
        self.assertEqual(self.job.plan("bridges", 100)["eligible"], 0)
        self.assertEqual(self.job.plan("parents", 100)["eligible"], 1)
        from backend.service import select

        a = analyze(self.c)
        chains = select(a, "chains", "", False, "", 0, 0, 0, 0, 0, "", True, 0, 40)
        self.assertEqual(chains["total"], 2)
        self.assertEqual({r["firstPost"] for r in chains["rows"]}, {"101"})
        p = self.job.plan("parents", 100)
        self.execute(
            p, 200, dict(data=[dict(id="203", author_id="223", conversation_id="203")])
        )
        self.assertEqual(
            len([e for e in analyze(self.c)["events"] if e["action"] == "onRoot"]), 1
        )

    def test_periods(self):
        from urllib.parse import parse_qs, urlparse

        from backend.auto import candidates, dated_feed, expected_page, options

        day = "2024-01-02"
        args = dict(start=day, end=day)
        for start, end in [("2024-01-03", day), ("2024-02-31", ""), (None, day)]:
            with self.assertRaises(ValueError):
                self.job.plan("incoming", 10, start=start, end=end)
            with self.assertRaises(ValueError):
                options(dict(start=start, end=end))
        store.post(
            self.c,
            dict(
                tweet_id="103",
                author_id="111",
                like_count=5,
                created_at=day + "T23:59:59Z",
                parent_tweet_id="500",
                target_id="222",
            ),
            "fixture",
        )
        store.post(
            self.c,
            dict(
                tweet_id="104",
                author_id="111",
                like_count=7,
                created_at="2024-01-03T00:00:00Z",
                parent_tweet_id="501",
                target_id="222",
            ),
            "fixture",
        )
        self.assertEqual(self.job.plan("refresh", 10, **args)["eligible"], 3)
        self.assertEqual(self.job.plan("likers", 10, **args)["eligible"], 1)
        self.assertEqual(self.job.plan("likers", 10, "104", **args)["eligible"], 0)
        self.assertEqual(self.job.plan("parents", 10, **args)["eligible"], 1)
        self.assertEqual(
            candidates(self.c, "parents", 1, 100, **args), [("parents", "500", None)]
        )
        self.assertEqual(
            candidates(self.c, "likes", 1, 100, **args),
            [("likes", "103", 5), ("likes", "101", None)],
        )
        snow = str((1704153600000 - 1288834974657) << 22)
        store.like(self.c, snow, "111", "like.js")
        self.assertEqual(self.job.plan("authors", 10, **args)["eligible"], 1)
        self.assertEqual(self.job.plan("authors", 10, end="2024-01-01")["eligible"], 0)
        url = dated_feed(day, day)
        self.assertIn(
            "since:2024-01-02 until:2024-01-03", parse_qs(urlparse(url).query)["q"][0]
        )
        self.assertFalse(expected_page("https://x.com/search?q=other", url))
        plan = self.job.plan("incoming", 10, **args)
        self.assertEqual(plan["end"], "2024-01-03T00:00:00Z")
        self.execute(plan, 200, dict(data=[], meta=dict(next_token="next")))
        self.assertTrue(self.job.plan("incoming", 10, **args)["resume"])
        self.assertFalse(self.job.plan("incoming", 10)["resume"])
        self.assertFalse(self.job.plan("incoming", 10, start="2024-01-03")["resume"])

    def test_liked_authors(self):
        for i in ("101", "222", "333", "444"):
            store.like(self.c, i, "111", "like.js")
        store.like(self.c, "555", store.person(self.c, num="222"), "fixture")
        plan = self.job.plan("authors", 100)
        self.assertEqual((plan["eligible"], plan["cap"], plan["usd"]), (3, 3, 0.015))
        store.post(self.c, dict(tweet_id="444", author_id="111"), "fixture")
        status = self.execute(
            plan,
            200,
            dict(
                data=[
                    dict(id="333", author_id="777", created_at="2024-01-03T00:00:00Z")
                ],
                errors=[dict(resource_id="222")],
            ),
        )
        self.assertEqual(status["added"], 1)
        self.assertEqual(self.calls[-1].url.params["ids"], "333,222")
        self.assertEqual(
            self.calls[-1].url.params["tweet.fields"], "author_id,created_at"
        )
        self.assertNotIn("expansions", self.calls[-1].url.params)
        events = [
            (e["k"], e["at"])
            for e in analyze(self.c)["events"]
            if e["action"] == "given"
        ]
        self.assertEqual(events, [("777", None)])
        self.assertEqual(self.job.plan("authors", 100)["eligible"], 0)
        self.c.execute(
            "update collection_progress set at='2020-01-01' where mode='xauthors'"
        )
        self.assertEqual(self.job.plan("authors", 100)["eligible"], 1)

    def test_liker_pacing(self):
        for i, n in [("101", 10), ("102", 1)]:
            store.post(
                self.c, dict(tweet_id=i, author_id="111", like_count=n), "fixture"
            )
        self.job.plan("likers", 10)
        self.assertEqual(self.job.ticket[5][0], "102")
        data = dict(meta=dict(result_count=0))
        for remaining, delay in [
            (None, 12.1),
            ("9", 0),
            ("0", None),
        ]:
            self.c.execute("delete from collection_progress where mode='xlikers'")
            plan = self.job.plan("likers", 10, priority=True)
            self.assertEqual(self.job.ticket[5][0], "101")
            self.headers = (
                {
                    "x-rate-limit-remaining": remaining,
                    "x-rate-limit-reset": str(int(time.time() + 600)),
                }
                if remaining
                else {}
            )
            self.pages = [(200, data), (200, data)]
            with patch.object(self.job.stop, "wait") as wait:
                self.job.start(plan["ticket"], True, "fakeToken123")
                self.job.thread.join(4)
                if delay is not None:
                    if delay:
                        wait.assert_called_once_with(delay)
                    else:
                        wait.assert_not_called()
                    self.assertEqual(self.job.status["state"], "finished")
                else:
                    wait.assert_not_called()
                    self.assertEqual(self.job.status["state"], "rate")
                    self.assertEqual(self.job.status["pages"], 1)

    def test_liker_cost_counts_distinct_users_across_posts(self):
        for i in ("101", "102"):
            store.post(
                self.c, dict(tweet_id=i, author_id="111", like_count=1), "fixture"
            )
        self.headers = {
            "x-rate-limit-remaining": "5",
            "x-rate-limit-reset": str(int(time.time() + 300)),
        }
        data = dict(data=[dict(id="222", username="sam")], meta=dict(result_count=1))
        self.pages = [(200, data)]
        result = self.execute(self.job.plan("likers", 100), 200, data)
        self.assertEqual(
            (result["pages"], result["read"], result["distinct"]), (2, 2, 1)
        )
        self.assertEqual((result["usd"], result["user_usd"]), (0.01, 0.01))

    def test_dated_liker_queue(self):
        for i, day in [("101", "02"), ("102", "02"), ("103", "03")]:
            store.post(
                self.c,
                dict(
                    tweet_id=i,
                    author_id="111",
                    like_count=1,
                    created_at=f"2024-01-{day}T00:00:00Z",
                ),
                "fixture",
            )
        dates = dict(start="2024-01-02", end="2024-01-02")
        plan = self.job.plan("likers", 1, **dates)
        self.assertEqual(plan["pending_posts"], 2)
        result = self.execute(
            plan,
            200,
            dict(data=[dict(id="222", username="sam")], meta=dict(result_count=1)),
        )
        self.assertEqual(
            (
                result["initial_posts"],
                result["pending_posts"],
                result["completed_posts"],
            ),
            (2, 1, 1),
        )
        self.assertEqual(self.job.plan("likers", 1, **dates)["eligible"], 1)
        self.assertEqual(self.job.plan("likers", 1)["eligible"], 2)
        self.assertEqual(len(self.calls), 1)

    def test_inferred_likes_are_optional_and_not_facts(self):
        from backend import like_tools
        from backend.auto import candidates

        store.post(
            self.c,
            dict(
                tweet_id="301",
                author_id="222",
                author_handle="sam",
                parent_tweet_id="101",
                target_id="111",
            ),
            "fixture",
        )
        store.post(self.c, dict(tweet_id="302", author_id="222", root=True), "fixture")
        for i, parent in [("201", "301"), ("202", "302"), ("203", "302")]:
            store.post(
                self.c,
                dict(
                    tweet_id=i,
                    author_id="111",
                    parent_tweet_id=parent,
                    target_id="222",
                    like_count=1,
                ),
                "fixture",
            )
        store.like(self.c, "203", "222", "fixture")
        stats = like_tools.suggestions(
            self.c, "111", "", "", "", False, "", 0, 10, "", True
        )
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["stats"]["direct"]["hits"], 1)
        self.assertEqual(like_tools.deferred(self.c, "111", "mutual"), {"201"})
        self.assertEqual(like_tools.deferred(self.c, "111", "direct"), {"201", "202"})
        plan = self.job.plan("likers", 100, skip="direct")
        self.assertEqual((plan["eligible"], plan["deferred_posts"]), (0, 2))
        self.assertEqual(
            self.job.plan("likers", 100, "201", skip="direct")["eligible"], 1
        )
        self.assertNotIn(
            ("likes", "201", 1), candidates(self.c, "likes", 0, 20, skip="mutual")
        )
        self.assertEqual(self.c.execute("select count(*) from likes").fetchone()[0], 1)
        self.assertEqual(self.job.plan("likers", 10)["eligible"], 2)
        self.c.execute(
            "insert into collection_progress values('xlikers','201',?,'next:abc',0,1)",
            (store.now(),),
        )
        self.assertEqual(self.job.plan("likers", 10, skip="direct")["eligible"], 1)
        self.assertEqual(self.job.ticket[5], ["201"])

    def test_liked_profiles_and_archive(self):
        import json

        from backend import like_tools
        from backend.auto import candidates, options

        for i in ("900", "901", "902", "903"):
            store.like(self.c, i, "111", "like.js")
        store.post(
            self.c,
            dict(
                tweet_id="201",
                author_handle="sam",
                author_id="222",
                parent_tweet_id="101",
            ),
            "fixture",
        )
        self.assertEqual(
            candidates(self.c, "profiles", 0, 1), [("profiles", "sam", None)]
        )
        with self.assertRaises(ValueError):
            options(dict(mode="profiles", handle="../home"))
        self.assertEqual(
            like_tools.match_profile(
                self.c,
                "111",
                "sam",
                [
                    dict(tweet_id="900", author_handle="sam", author_id="222"),
                    dict(tweet_id="901", author_handle="other"),
                    dict(tweet_id="902", author_handle="sam", author_id="333"),
                    dict(tweet_id="999", author_handle="sam"),
                ],
            ),
            1,
        )
        self.assertIsNone(
            self.c.execute("select i from tweets where i='999'").fetchone()
        )
        folder = self.s.folder
        (folder / "account.js").write_text(
            json.dumps([dict(account=dict(username=store.ME, accountId="111"))])
        )
        data = [
            dict(
                tweet=dict(
                    in_reply_to_status_id_str="901",
                    in_reply_to_user_id_str="333",
                    entities=dict(
                        media=[
                            dict(source_status_id_str="902", source_user_id_str="222"),
                            dict(source_status_id_str="903", source_user_id_str="222"),
                            dict(source_status_id_str="903", source_user_id_str="333"),
                        ]
                    ),
                )
            )
        ]
        (folder / "tweets.js").write_text(
            "window.YTD.tweets.part0 = " + json.dumps(data)
        )
        self.assertEqual(
            like_tools.match_archive(self.c, folder),
            dict(matched=2, replies=1, media=1, conflicts=1),
        )
        self.assertEqual(like_tools.match_archive(self.c, folder)["matched"], 0)
        self.assertEqual(self.job.plan("authors", 100)["eligible"], 1)
        self.assertEqual(
            self.c.execute(
                "select count(*) from likes where at is not null"
            ).fetchone()[0],
            0,
        )

    def test_progress_snapshot(self):
        from backend import task_progress
        from backend.auto import MODES, options
        from backend.xapi import LOOKUP, PARENTS, SEARCH

        store.like(self.c, "401", "111", "like.js")
        store.like(self.c, "402", "111", "like.js")
        store.post(
            self.c,
            dict(tweet_id="401", author_id="222", created_at="2024-01-02T00:00:00Z"),
            "fixture",
        )
        self.c.commit()
        current = self.job.plan("missing", 100)

        def totals(kind, **kwargs):
            return {
                r["mode"]: r
                for r in task_progress.snapshot(self.s.folder, kind, **kwargs)["rows"]
            }

        web = totals("tasks")
        self.assertEqual(set(web), set(MODES))
        self.assertEqual((web["favorites"]["done"], web["favorites"]["left"]), (1, 1))
        self.assertEqual(totals("tasks", start="2024-01-03")["favorites"]["done"], 0)
        api = totals("paid")
        self.assertEqual(
            set(api), set(LOOKUP) | set(PARENTS) | set(SEARCH) | {"authors", "likers"}
        )
        self.assertEqual(api["missing"]["left"], current["eligible"])
        self.assertEqual(self.job.ticket[0], current["ticket"])
        self.assertIsNone(api["incoming"]["left"])
        self.assertFalse(self.calls)
        with self.assertRaises(ValueError):
            options(dict(mode="favorites", rounds=-1))
        self.assertEqual(options(dict(mode="favorites", rounds=2000))["rounds"], 2000)
        self.assertEqual(options(dict(mode="favorites", parallel=3))["parallel"], 1)

    def test_likers_per_post(self):
        store.post(
            self.c, dict(tweet_id="101", author_id="111", like_count=3), "fixture"
        )
        store.post(
            self.c, dict(tweet_id="201", author_id="222", like_count=3), "fixture"
        )
        self.assertEqual(self.job.plan("likers", 2, "201")["eligible"], 0)
        self.assertEqual(self.job.plan("likers", 2, "102")["eligible"], 0)
        with self.assertRaises(ValueError):
            self.job.plan("likers", 1, "../")
        p = self.job.plan("likers", 2, "101")
        self.assertEqual((p["eligible"], p["estimate"], p["usd"]), (1, 3, 0.02))
        self.assertEqual(p["user_usd"], 0.02)
        data = [
            dict(id="222", username="sam", name="Sam"),
            dict(id="111", username=store.ME),
        ]
        st = self.execute(p, 200, dict(data=data, meta=dict(next_token="next")))
        self.assertEqual((st["added"], st["state"]), (1, "limit"))
        self.assertEqual(
            (
                st["initial_posts"],
                st["pending_posts"],
                st["unfinished_posts"],
                st["completed_posts"],
            ),
            (1, 1, 1, 0),
        )
        self.assertEqual(self.calls[-1].url.path, "/2/tweets/101/liking_users")
        self.assertEqual(self.calls[-1].url.params["max_results"], "2")
        p = self.job.plan("likers", 2)
        st = self.execute(
            p,
            200,
            dict(
                data=[data[0], dict(id="333", username="test")],
                meta=dict(result_count=2),
            ),
        )
        self.assertEqual(self.calls[-1].url.params["pagination_token"], "next")
        self.assertEqual(
            (
                st["initial_posts"],
                st["pending_posts"],
                st["unfinished_posts"],
                st["completed_posts"],
            ),
            (1, 0, 0, 1),
        )
        self.assertEqual(st["added"], 1)
        self.assertEqual(
            self.c.execute(
                "select count(*) from likes where i='101' and at is null"
            ).fetchone()[0],
            2,
        )
        self.assertEqual(self.job.plan("likers", 2)["eligible"], 0)
        self.c.execute("update tweets set likes=5 where i='101'")
        self.assertEqual(self.job.plan("likers", 2)["eligible"], 1)
        self.assertEqual(self.job.plan("likers", 2)["recheck_posts"], 1)

    def test_union(self):
        for i, n in [("105", None), ("106", 2)]:
            store.post(
                self.c,
                dict(tweet_id=i, author_id="111", parent_tweet_id="99", like_count=n),
                "fixture",
            )
        self.assertEqual(self.job.plan("gaps", 200)["eligible"], 3)
        self.assertEqual(self.job.plan("gaps", 2)["cap"], 2)

    def test_lookup_and_confirmation(self):
        p = self.job.plan("missing", 200)
        self.assertEqual((p["cap"], p["usd"]), (1, 0.005))
        with self.assertRaises(ValueError):
            self.job.start(p["ticket"], False, "fakeToken123")
        self.assertFalse(self.calls)
        result = self.execute(
            p,
            200,
            dict(
                data=[
                    dict(
                        id="101",
                        author_id="111",
                        public_metrics={"like_count": 14, "reply_count": 8},
                    )
                ]
            ),
        )
        self.assertEqual(result["state"], "finished")
        self.assertEqual(self.calls[0].url.params["ids"], "101")
        self.assertEqual(
            tuple(
                self.c.execute(
                    "select likes,replies from tweets where i='101'"
                ).fetchone()
            ),
            (14, 8),
        )
        with self.assertRaises(ValueError):
            self.job.start(p["ticket"], True, "fakeToken123")
        self.assertEqual(self.job.plan("missing", 200)["cap"], 0)

    def test_history_continuation_and_increment(self):
        p = self.job.plan("incoming", 10)
        data = [
            dict(
                id=str(n),
                author_id="222",
                in_reply_to_user_id="111",
                conversation_id="101",
                referenced_tweets=[dict(type="replied_to", id="101")],
            )
            for n in range(200, 210)
        ]
        st = self.execute(p, 200, dict(data=data, meta=dict(next_token="cursor")))
        self.assertEqual(st["state"], "limit")
        self.assertEqual(st["added"], 10)
        self.assertEqual(self.calls[0].url.params["max_results"], "10")
        self.assertEqual(len(analyze(self.c)["events"]), 10)
        self.job = PaidReads(self.s)
        q = self.job.plan("incoming", 10)
        self.assertTrue(q["resume"])
        from backend.task_progress import summary

        stats = next(
            r for r in summary(self.c, "paid")["rows"] if r["mode"] == "incoming"
        )
        self.assertEqual(stats["done"], 10)
        self.assertIsNone(stats["left"])
        st = self.execute(q, 200, dict(data=data[:1], meta=dict(result_count=1)))
        self.assertEqual(st["added"], 0)
        self.assertEqual(self.calls[1].url.params["next_token"], "cursor")
        self.assertEqual(self.job.plan("incoming", 10)["start"], p["end"])
        self.assertEqual(self.job.plan("new", 10)["start"], "2024-01-02T00:00:01Z")

    def test_error_no_retry(self):
        p = self.job.plan("incoming", 100)
        st = self.execute(p, 429, dict(errors=[{}]))
        self.assertEqual(st["code"], 429)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.job.plan("incoming", 100)["start"], p["start"])
        with self.assertRaises(ValueError):
            self.job.plan("incoming", 9)
        self.c.execute("delete from import_history")
        with self.assertRaises(ValueError):
            self.job.plan("missing", 1)

    def test_skip_filled_after_preview(self):
        p = self.job.plan("missing", 1)
        self.c.execute("update tweets set likes=0")
        self.assertEqual(self.execute(p, 200, {})["state"], "finished")
        self.assertFalse(self.calls)
