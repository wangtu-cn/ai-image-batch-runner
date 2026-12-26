"""Exercise transient job queries with a fake clock and no network."""
from http.client import IncompleteRead
import io
import json
import ssl
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.request import Request
from urllib.response import addinfourl

from test_cli_recovery import BASE, JOB, KEY, LINK, PNG, PRIVATE, error, receipt
import async_jobs
from batch_timing import snapshot


class PollRecoveryTests(unittest.TestCase):
    def invoke(self, polls, *, accepted=None, lookup=False, timeout=60, success=False):
        clock = [0]
        events = []
        result = {}
        state = {"order": "original"}
        request = None
        if accepted is not None and not lookup:
            request = Request(BASE + "generations/async", data=b"{}")
        elif accepted is None:
            state.update(job_id=JOB, job_status="running")

        def wait(seconds):
            clock[0] += seconds

        with patch("time.monotonic", side_effect=lambda: clock[0]), patch("time.sleep", side_effect=wait), \
                patch("urllib.request.urlopen", side_effect=[accepted] if accepted is not None else []) as send, \
                patch("async_jobs.open_poll", side_effect=polls) as query, \
                patch("async_jobs.download_image", return_value=PNG) as download:
            args = (BASE.removesuffix("/images/"), KEY, request, timeout, "png",
                    result, state, lambda: None, events.append)
            if success:
                self.assertEqual(async_jobs.fetch_image(*args), PNG)
            else:
                with self.assertRaises(RuntimeError) as caught:
                    async_jobs.fetch_image(*args)
                events.append(str(caught.exception))
        self.assertEqual(send.call_count, int(accepted is not None))
        if accepted is not None:
            self.assertEqual(send.call_args.args[0].get_method(), "GET" if lookup else "POST")
        self.assertEqual(query.call_count, len(polls))
        self.assertEqual(len({id(call.args[0]) for call in query.call_args_list}), len(polls))
        for call in query.call_args_list:
            req = call.args[0]
            self.assertEqual((req.get_method(), req.full_url, req.data), ("GET", BASE + "jobs/" + JOB, None))
            self.assertEqual(req.unredirected_hdrs["Authorization"], "Bearer " + KEY)
        self.assertEqual(download.call_count, int(success))
        self.assertEqual(result["polls"], len(polls) + int(lookup))
        self.assertEqual(result["poll_retries"], len(result["poll_retry_reasons"]))
        if polls:
            self.assertEqual(state["job_id"], JOB)
        for private in (KEY, PRIVATE, "files.example.com"):
            self.assertNotIn(private, json.dumps([result, events, state]))
        self.timeouts = [c.kwargs["timeout"] for c in query.call_args_list]
        return result

    def test_two_transient_failures_keep_the_original_job_and_deadline(self):
        row = self.invoke([URLError(ConnectionResetError(PRIVATE)), error(503), receipt("succeeded")],
                          accepted=receipt("queued", 202), success=True)
        self.assertEqual(self.timeouts, [58, 57, 55])
        self.assertEqual(row["poll_retry_reasons"], ["connection", "http_503"])
        self.assertEqual((row["poll_seconds"], row["api_seconds"]), (5, 5))
        self.assertEqual((snapshot(row)["poll_retries"], snapshot(row)["poll_retry_wait_seconds"]), (2, 3))
        self.assertEqual(row["http_status"], 200)

    def test_resume_can_recover_interrupted_body_after_lookup(self):
        class Broken(io.BytesIO):
            status = 200

            def read(self):
                raise IncompleteRead(PRIVATE.encode())

        row = self.invoke([Broken(), receipt("succeeded")], accepted=receipt("running"),
                          lookup=True, success=True)
        self.assertEqual(row["poll_retry_reasons"], ["incomplete_read"])
        self.assertNotIn("submit_seconds", row)

    def test_successful_intermediate_polls_do_not_reset_budget(self):
        row = self.invoke([error(502), receipt("running"), error(504), receipt("running"), TimeoutError(PRIVATE)])
        self.assertEqual(row["poll_retry_reasons"], ["http_502", "http_504"])
        self.assertEqual(row["job_status"], "running")
        self.assertIsNone(row.get("http_status"))  # no stale 200 when the last query never got headers
        self.assertEqual(row["poll_seconds"], 7)

    def test_limited_time_does_not_start_a_late_retry(self):
        row = self.invoke([TimeoutError(), TimeoutError()], timeout=2)
        self.assertEqual(self.timeouts, [2, 1])
        self.assertEqual((row["poll_retries"], row["poll_retry_wait_seconds"]), (1, 1))

    def test_never_repeat_submission_or_lookup(self):
        for lookup in (False, True):
            for failure in (error(503), TimeoutError(PRIVATE)):
                with self.subTest(lookup=lookup, failure=type(failure)):
                    row = self.invoke([], accepted=failure, lookup=lookup)
                    self.assertEqual(row["poll_retries"], 0)

    def test_nontransient_or_untrusted_responses_are_not_retried(self):
        throttled = error(503)
        throttled.headers["Retry-After"] = "120"
        for failure in (error(401), error(403), error(404), error(429), throttled, URLError(ssl.SSLError(PRIVATE)),
                        io.BytesIO(b"{"), io.BytesIO(b"{}"), receipt("expired"), receipt("unknown"),
                        receipt("failed"), receipt("succeeded", job="imgjob_" + "b" * 32)):
            with self.subTest(failure=type(failure)):
                row = self.invoke([failure])
                self.assertEqual(row["poll_retries"], 0)

    def test_no_following_redirects_in_poll_transport(self):
        url = BASE + "jobs/" + JOB
        response = addinfourl(io.BytesIO(), {"location": LINK}, url, 302)
        response.msg = "Moved"
        with patch("urllib.request.getproxies", return_value={}), \
                patch("urllib.request.HTTPSHandler.https_open", return_value=response) as handler, \
                self.assertRaises(RuntimeError) as caught:
            async_jobs.read_job(Request(url), 1, {}, poll=True)
        handler.assert_called_once()
        self.assertIn("302", str(caught.exception))
        self.assertNotIn(PRIVATE, str(caught.exception))

    def test_invalid_job_id_never_reaches_transport(self):
        with patch("async_jobs.open_poll") as query, self.assertRaisesRegex(RuntimeError, "Invalid job ID"):
            async_jobs.poll_job(BASE, KEY, "lookup", 1000, {}, None)
        query.assert_not_called()
