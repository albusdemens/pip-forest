import asyncio
import json

import pytest

from microduck.commands import CommandError, Intent, LocalInterpreter, RaonInterpreter, parse_intent


@pytest.mark.parametrize(
    "payload",
    [
        '{"action":"walk","vx":999}',
        '{"action":"walk","vy":0.1}',
        '{"action":"walk","vx":NaN}',
        '{"action":"walk","vx":"0.15"}',
        '{"action":"shell","command":"echo danger"}',
        '{"action":"stop","vx":0.1}',
        '{"action":"turn","yaw":0.5,"vx":0.1}',
        '{"action":"goto","target":"missing"}',
        '{"action":"walk","vx":0.1,"duration":1000}',
        '{"action":"walk","vx":0.1,"duration":0}',
        '{"action":"walk","vx":0.1,"duration":-3}',
        '{"action":"walk","vx":0.1,"duration":Infinity}',
        '{"action":"walk","vx":true}',
        '{"action":"turn","yaw":NaN}',
        '{"action":"turn","yaw":0}',
        '[{"action":"walk","vx":0.1},{"action":"turn","yaw":0.5}]',
        'Here is your command: {"action":"stop"}',
        '```json\n{"action":"stop"}\n```',
        '{"action":"stop","extra":true}',
    ],
)
def test_rejects_untrusted_or_out_of_bounds_responses(payload):
    with pytest.raises(CommandError):
        parse_intent(payload, {"clearing": [0, 0]})


def test_accepts_bounded_intents():
    intent = parse_intent('{"action":"walk","vx":0.15,"duration":3}', {})
    assert intent.vx == 0.15
    assert intent.duration == 3
    assert (
        parse_intent('{"action":"goto","target":"clearing"}', {"clearing": [0, 0]}).target
        == "clearing"
    )


@pytest.mark.parametrize("text", ["stop!", "STOP", "halt.", "freeze?", "멈춰", "정지!"])
async def test_stop_does_not_require_cli(tmp_path, text):
    parser = RaonInterpreter(tmp_path, executable="not-an-installed-cli")
    assert (await parser.interpret(text, {})).action == "stop"


async def test_cli_json_contract_and_no_shell(tmp_path, monkeypatch):
    monkeypatch.delenv("RAON_MODEL", raising=False)
    called = {}

    class Process:
        returncode = 0

        async def communicate(self, prompt):
            called["prompt"] = prompt.decode()
            return json.dumps(
                {"result": '{"action":"turn","yaw":-0.4}', "is_error": False}
            ).encode(), b""

    async def create(*args, **kwargs):
        called.update(args=args, kwargs=kwargs)
        return Process()

    monkeypatch.setattr("microduck.commands.shutil.which", lambda _: "/bin/zoicode")
    monkeypatch.setattr("microduck.commands.asyncio.create_subprocess_exec", create)
    parser = RaonInterpreter(tmp_path)
    intent = await parser.interpret("turn right; $(echo injected)", {})
    assert intent == Intent(action="turn", yaw=-0.4)
    assert called["args"][:4] == ("/bin/zoicode", "-p", "--output-format", "json")
    assert called["kwargs"]["stdin"] == asyncio.subprocess.PIPE
    assert called["kwargs"]["stderr"] == asyncio.subprocess.DEVNULL
    assert "turn right; $(echo injected)" in called["prompt"]
    assert "injected" not in " ".join(called["args"])
    assert called["args"][-2:] == ("--model", "raon-1-mini")


async def test_timeout_kills_process_group(tmp_path, monkeypatch):
    killed = []

    class Process:
        returncode = None
        pid = 12345

        async def communicate(self, prompt):
            await asyncio.sleep(2)

        async def wait(self):
            self.returncode = -9

    async def create(*args, **kwargs):
        return Process()

    monkeypatch.setattr("microduck.commands.shutil.which", lambda _: "/bin/zoicode")
    monkeypatch.setattr("microduck.commands.asyncio.create_subprocess_exec", create)
    monkeypatch.setattr("microduck.commands.os.killpg", lambda pid, sig: killed.append(pid))
    with pytest.raises(CommandError, match="timed out"):
        await RaonInterpreter(tmp_path, timeout=0.01).interpret("walk forward", {})
    assert killed == [12345]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Stop!", Intent(action="stop")),
        ("Walk forward slowly for five seconds.", Intent(action="walk", vx=0.1)),
        ("Move backwards for 2.5 seconds", Intent(action="walk", vx=-0.15, duration=2.5)),
        ("Turn LEFT for two seconds", Intent(action="turn", yaw=0.55, duration=2)),
        ("Turn right", Intent(action="turn", yaw=-0.5)),
        ("Go to the clearing.", Intent(action="goto", target="clearing", duration=60)),
        ("Move towards a rabbit.", Intent(action="approach", target="rabbit", duration=60)),
    ],
)
async def test_local_commands(text, expected):
    world = {
        "landmarks": {"clearing": [0, 0]},
        "vision": {"fresh": True, "target_labels": ["rabbit"]},
    }
    assert await LocalInterpreter().interpret(text, world) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "go to the sea",
        "go to a rabbit",
        "turn left then walk forward",
        "do not turn right",
        "walk forward for 2 metres",
        "turn left 90 degrees",
        "walk forward for 0 seconds",
        "walk forward for 9999 seconds",
        "walk forward for minus seconds",
        "print 'turn left'",
    ],
)
async def test_local_rejects_unknown_or_stale_commands(text):
    world = {"vision": {"fresh": False, "target_labels": ["rabbit"]}}
    with pytest.raises(CommandError):
        await LocalInterpreter().interpret(text, world)


async def test_cli_model_override_and_private_error(tmp_path, monkeypatch):
    class Failed:
        returncode = 1

        async def communicate(self, prompt):
            return b"", b"private diagnostic"

    async def create(*args, **kwargs):
        assert args[-2:] == ("--model", "user-choice")
        return Failed()

    monkeypatch.setenv("RAON_MODEL", "user-choice")
    monkeypatch.setattr("microduck.commands.shutil.which", lambda _: "/bin/zoicode")
    monkeypatch.setattr("microduck.commands.asyncio.create_subprocess_exec", create)
    with pytest.raises(CommandError, match="zoicode --setup") as exc:
        await RaonInterpreter(tmp_path).interpret("walk forward", {})
    assert "private diagnostic" not in str(exc.value)


def test_navigation_gets_time_to_arrive_and_respects_explicit_limits():
    assert parse_intent('{"action":"approach","target":"rabbit"}', {}, ["rabbit"]).duration == 60
    assert parse_intent('{"action":"goto","target":"home"}', {"home": [0, 0]}).duration == 60
    timed = parse_intent('{"action":"approach","target":"rabbit","duration":4}', {}, ["rabbit"])
    assert timed.duration == 4
    assert parse_intent('{"action":"walk","vx":0.15}', {}).duration == 5
