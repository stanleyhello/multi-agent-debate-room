import importlib
import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from google.api.httpbody_pb2 import HttpBody
from google.api_core import exceptions as google_errors
from google.auth.exceptions import DefaultCredentialsError, RefreshError
from google.cloud import aiplatform_v1beta1
from pydantic import ValidationError

from llama import Settings
from main import app

COMPLETION = {
    "id": "chatcmpl-test",
    "model": "meta/llama-3.3-70b-instruct-maas",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "A reasoned argument."},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 8, "completion_tokens": 4, "total_tokens": 12},
}


class ChatTest(unittest.TestCase):
    def setUp(self) -> None:
        settings = Settings(
            _env_file=None,
            google_cloud_project="test-project",
            google_cloud_location="us-central1",
            llama_model_id="meta/llama-3.3-70b-instruct-maas",
            llama_timeout_seconds=12,
        )
        settings_patch = patch("main.Settings", return_value=settings)
        settings_patch.start()
        self.addCleanup(settings_patch.stop)

        endpoint_path = aiplatform_v1beta1.PredictionServiceClient.endpoint_path
        sdk_patch = patch("llama.aiplatform_v1beta1.PredictionServiceClient", autospec=True)
        self.sdk_class = sdk_patch.start()
        self.addCleanup(sdk_patch.stop)
        self.sdk = self.sdk_class.return_value
        self.sdk.endpoint_path.side_effect = endpoint_path
        self.sdk.chat_completions.return_value = [
            HttpBody(content_type="application/json", data=json.dumps(COMPLETION).encode())
        ]
        self.client = self.enterContext(TestClient(app))

    def test_health_does_not_call_model(self) -> None:
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        self.sdk.chat_completions.assert_not_called()

    def test_local_frontend_origin_can_post_chat(self) -> None:
        response = self.client.options(
            "/chat/completions",
            headers={
                "Origin": "http://127.0.0.1:4173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["access-control-allow-origin"],
            "http://127.0.0.1:4173",
        )

    def test_completion_and_sdk_request(self) -> None:
        messages = [
            {"role": "system", "content": "You are a debater."},
            {"role": "user", "content": "Make an opening argument."},
            {"role": "assistant", "content": "Here is my position."},
            {"role": "user", "content": "Provide supporting evidence."},
        ]
        response = self.client.post(
            "/chat/completions",
            json={"messages": messages, "temperature": 0.3, "max_tokens": 128},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), COMPLETION)
        self.sdk_class.assert_called_once_with(
            client_options={"api_endpoint": "us-central1-aiplatform.googleapis.com"}
        )
        kwargs = self.sdk.chat_completions.call_args.kwargs
        request = kwargs["request"]
        self.assertIsInstance(request, aiplatform_v1beta1.ChatCompletionsRequest)
        self.assertEqual(
            request.endpoint,
            "projects/test-project/locations/us-central1/endpoints/openapi",
        )
        self.assertEqual(request.http_body.content_type, "application/json")
        self.assertEqual(
            json.loads(request.http_body.data),
            {
                "messages": messages,
                "temperature": 0.3,
                "max_tokens": 128,
                "model": COMPLETION["model"],
                "stream": False,
            },
        )
        self.assertEqual(kwargs["timeout"], 12)
        self.assertIsNone(kwargs["retry"])

    def test_defaults(self) -> None:
        response = self.client.post(
            "/chat/completions", json={"messages": [{"role": "user", "content": "Hi"}]}
        )
        self.assertEqual(response.status_code, 200)
        request = self.sdk.chat_completions.call_args.kwargs["request"]
        payload = json.loads(request.http_body.data)
        self.assertEqual(payload["temperature"], 0.7)
        self.assertEqual(payload["max_tokens"], 1024)

    def test_invalid_inputs_do_not_call_model(self) -> None:
        message = {"role": "user", "content": "Hi"}
        invalid_bodies = [
            {},
            {"messages": []},
            {"messages": [message] * 101},
            {"messages": [{"role": "tool", "content": "Hi"}]},
            {"messages": [{"role": "user", "content": ""}]},
            {"messages": [{"role": "user", "content": " \n"}]},
            {"messages": [{"role": "user", "content": 1}]},
            {"messages": [{"role": "user", "content": "Hi", "unknown": True}]},
            *[
                {"messages": [message], "max_tokens": value}
                for value in (0, 8193, True, 1.5)
            ],
            *[
                {"messages": [message], "temperature": value}
                for value in (-0.1, 2.1, "NaN")
            ],
            {"messages": [message], "stream": True},
            {"messages": [message], "model": "another-model"},
        ]
        for body in invalid_bodies:
            with self.subTest(body=body):
                response = self.client.post("/chat/completions", json=body)
                self.assertEqual(response.status_code, 422)
        self.sdk.chat_completions.assert_not_called()

    def test_parameter_boundaries(self) -> None:
        for max_tokens, temperature in ((1, 0), (8192, 2)):
            with self.subTest(max_tokens=max_tokens, temperature=temperature):
                response = self.client.post(
                    "/chat/completions",
                    json={
                        "messages": [{"role": "user", "content": "Hi"}],
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                    },
                )
                self.assertEqual(response.status_code, 200)

    def test_system_only_request_is_rejected_before_calling_model(self) -> None:
        for messages in (
            [{"role": "system", "content": "string"}],
            [
                {"role": "system", "content": "Be concise."},
                {"role": "system", "content": "Use evidence."},
            ],
        ):
            with self.subTest(messages=messages):
                response = self.client.post(
                    "/chat/completions",
                    json={
                        "messages": messages,
                        "max_tokens": 1024,
                        "temperature": 0.7,
                    },
                )
                self.assertEqual(response.status_code, 422)
                error = response.json()["detail"][0]
                self.assertEqual(error["loc"], ["body", "messages"])
                self.assertIn("At least one non-system message is required", error["msg"])
        self.sdk.chat_completions.assert_not_called()

    def test_assistant_input_remains_accepted(self) -> None:
        response = self.client.post(
            "/chat/completions",
            json={"messages": [{"role": "assistant", "content": "Here is my position."}]},
        )
        self.assertEqual(response.status_code, 200)

    def test_upstream_failures_are_sanitized(self) -> None:
        cases = [
            (google_errors.DeadlineExceeded, 504),
            (google_errors.ResourceExhausted, 429),
            (google_errors.TooManyRequests, 429),
            (google_errors.ServiceUnavailable, 503),
            (RefreshError, 503),
            (google_errors.PermissionDenied, 502),
            (google_errors.Unauthenticated, 502),
            (google_errors.InvalidArgument, 502),
            (google_errors.InternalServerError, 502),
        ]
        for error_type, status in cases:
            with self.subTest(error_type=error_type):
                self.sdk.chat_completions.side_effect = error_type("private-provider-data")
                with self.assertLogs("main", level="WARNING") as logs:
                    response = self.client.post(
                        "/chat/completions",
                        json={"messages": [{"role": "user", "content": "Hi"}]},
                    )
                self.assertEqual(response.status_code, status)
                self.assertIn("detail", response.json())
                self.assertNotIn("private-provider-data", response.text)
                self.assertNotIn("private-provider-data", "".join(logs.output))

    def test_error_during_response_iteration(self) -> None:
        def fail():
            yield HttpBody(data=b"{")
            raise google_errors.DeadlineExceeded("private-provider-data")

        self.sdk.chat_completions.return_value = fail()
        with self.assertLogs("main", level="WARNING"):
            response = self.client.post(
                "/chat/completions", json={"messages": [{"role": "user", "content": "Hi"}]}
            )
        self.assertEqual(response.status_code, 504)

    def test_malformed_upstream_responses(self) -> None:
        for data in (b"", b"not-json", b"\xff", b"{}", b'{"choices": []}'):
            with self.subTest(data=data):
                self.sdk.chat_completions.return_value = [HttpBody(data=data)]
                with self.assertLogs("main", level="WARNING"):
                    response = self.client.post(
                        "/chat/completions",
                        json={"messages": [{"role": "user", "content": "Hi"}]},
                    )
                self.assertEqual(response.status_code, 502)

    def test_response_body_can_span_sdk_messages(self) -> None:
        data = json.dumps(COMPLETION).encode()
        self.sdk.chat_completions.return_value = iter(
            [HttpBody(data=data[:25]), HttpBody(data=data[25:])]
        )
        response = self.client.post(
            "/chat/completions", json={"messages": [{"role": "user", "content": "Hi"}]}
        )
        self.assertEqual(response.json(), COMPLETION)

    def test_openapi(self) -> None:
        response = self.client.get("/openapi.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["info"]["title"], "Debate Orchestrator")
        self.assertIn("/chat/completions", response.json()["paths"])

    def test_openapi_provides_a_working_user_message_example(self) -> None:
        schema = self.client.get("/openapi.json").json()
        examples = schema["components"]["schemas"]["ChatRequest"].get("examples", [])
        self.assertEqual(len(examples), 1)
        self.assertEqual(examples[0]["messages"][0]["role"], "user")
        response = self.client.post("/chat/completions", json=examples[0])
        self.assertEqual(response.status_code, 200)
        self.sdk.chat_completions.assert_called_once()

    def test_sample_import_does_not_call_cloud(self) -> None:
        self.sdk_class.reset_mock()
        importlib.import_module("llama_test")
        self.sdk_class.assert_not_called()
        self.sdk.chat_completions.assert_not_called()


class LifecycleTest(unittest.TestCase):
    def test_client_closed_on_shutdown(self) -> None:
        with patch("main.Settings"), patch("main.LlamaClient") as factory:
            with TestClient(app):
                factory.return_value.close.assert_not_called()
            factory.return_value.close.assert_called_once_with()

    def test_missing_credentials_fail_startup(self) -> None:
        with patch("main.Settings"), patch(
            "main.LlamaClient", side_effect=DefaultCredentialsError("ADC missing")
        ):
            with self.assertRaises(DefaultCredentialsError):
                with TestClient(app):
                    pass


class SettingsTest(unittest.TestCase):
    def test_project_is_required(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValidationError):
                Settings(_env_file=None)

    def test_environment_configuration(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_PROJECT": "test-project",
                "GOOGLE_CLOUD_LOCATION": "us-central1",
                "LLAMA_TIMEOUT_SECONDS": "30",
            },
            clear=True,
        ):
            settings = Settings(_env_file=None)
        self.assertEqual(settings.google_cloud_project, "test-project")
        self.assertEqual(settings.llama_timeout_seconds, 30)

    def test_invalid_configuration(self) -> None:
        for field, value in (
            ("google_cloud_project", ""),
            ("google_cloud_project", "../project"),
            ("google_cloud_location", "https://example.com"),
            ("llama_model_id", "not-a-model"),
            ("llama_timeout_seconds", 0),
            ("llama_timeout_seconds", 301),
        ):
            with self.subTest(field=field), patch.dict(os.environ, {}, clear=True):
                values = {"google_cloud_project": "test-project", field: value}
                with self.assertRaises(ValidationError):
                    Settings(_env_file=None, **values)


if __name__ == "__main__":
    unittest.main()
