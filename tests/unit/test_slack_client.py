"""Client Slack : dry-run sans webhook, envoi HTTP sinon."""
import responses

from sportdata.slack.notifier import SlackClient

HOOK = "https://hooks.slack.com/services/T000/B000/XXXX"


def test_dry_run_without_webhook():
    assert SlackClient("").send("hello") == "dry_run"


@responses.activate
def test_send_with_webhook():
    responses.post(HOOK, body="ok")
    assert SlackClient(HOOK).send("hello") == "envoye"
    assert responses.calls[0].request.body == b'{"text": "hello"}'


@responses.activate
def test_error_status():
    responses.post(HOOK, status=500)
    assert SlackClient(HOOK, retries=1).send("hello") == "erreur"
