"""Starting the service: python -m phone_print."""

import pytest

from phone_print import __main__ as main_mod
from phone_print.security import Accounts

PASSWORD = "a-long-password"


def write_config(tmp_path, extra="", account=True):
    path = tmp_path / "config.toml"
    path.write_text(
        f"studio_dir = '{tmp_path}'\ndata_dir = 'data'\n"
        f'machine = "Bambu Lab A1 0.4 nozzle"\nprinter_name = "P"\n{extra}',
        encoding="utf-8")
    if account:
        Accounts(tmp_path / "data" / "accounts.json").set_password("maker", PASSWORD)
    return path


class Serve:
    def __init__(self):
        self.calls = []

    def __call__(self, app, **kwargs):
        self.calls.append(kwargs)


def start(path, *more, elevated=False, names=(), passwords=()):
    serve = Serve()
    names, passwords = iter(names), iter(passwords)
    code = main_mod.main(["--config", str(path), *more], serve=serve,
                         elevated=lambda: elevated, studio_factory=lambda cfg: object(),
                         ask=lambda prompt: next(names),
                         ask_secret=lambda prompt: next(passwords))
    return code, serve


def test_refuses_to_start_without_an_account(tmp_path, capsys):
    code, serve = start(write_config(tmp_path, 'token = "old-token-from-before-0123"\n',
                                     account=False))
    assert code != 0 and serve.calls == []
    assert "--set-password" in capsys.readouterr().err


def test_refuses_to_run_as_administrator(tmp_path, capsys):
    code, serve = start(write_config(tmp_path), elevated=True)
    assert code != 0 and serve.calls == []
    assert "administrator" in capsys.readouterr().err


def test_serves_https_on_localhost_8790_and_says_so(tmp_path, capsys):
    code, serve = start(write_config(tmp_path))
    assert code == 0
    (call,) = serve.calls
    assert (call["host"], call["port"]) == ("127.0.0.1", 8790)
    assert call["ssl_certfile"].endswith("cert.pem") and call["ssl_keyfile"].endswith("key.pem")
    assert call["limit_concurrency"] == 40 and call["server_header"] is False
    assert call["proxy_headers"] is False and call["timeout_keep_alive"] <= 10
    out = capsys.readouterr().out
    assert "https://127.0.0.1:8790" in out
    assert "not as administrator" in out and "allow_send is off" in out


def test_set_password_asks_twice_and_does_not_serve(tmp_path, capsys):
    path = write_config(tmp_path, account=False)
    code, serve = start(path, "--set-password", names=["maker"],
                        passwords=[PASSWORD, PASSWORD])
    assert code == 0 and serve.calls == []
    assert Accounts(tmp_path / "data" / "accounts.json").check_password("maker", PASSWORD)
    assert PASSWORD not in capsys.readouterr().out


@pytest.mark.parametrize("passwords", [[PASSWORD, PASSWORD + "x"], ["short", "short"]])
def test_set_password_refuses_a_mismatch_or_a_short_one(tmp_path, passwords):
    path = write_config(tmp_path, account=False)
    code, serve = start(path, "--set-password", names=["maker"], passwords=passwords)
    assert code != 0 and serve.calls == []
    assert not Accounts(tmp_path / "data" / "accounts.json").has_account()


def test_missing_config_is_explained(tmp_path, capsys):
    code, serve = start(tmp_path / "nope.toml")
    assert code != 0 and "config.example.toml" in capsys.readouterr().err


def test_the_command_line_serves_on_the_guarded_listener(tmp_path, monkeypatch):
    """The real serve path, up to the point of running: same loop and listener."""
    import asyncio
    import socket

    import uvicorn

    from phone_print import security

    seen = {}

    def run(server, sockets=None):
        loop = server.config.get_loop_factory()()
        seen["loop"] = isinstance(loop, asyncio.SelectorEventLoop)
        loop.close()
        (listener,) = sockets
        seen["listener"] = type(listener) is security._Listener
        seen["address"] = listener.getsockname()[0]
        listener.close()

    monkeypatch.setattr(uvicorn.Server, "run", run)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    path = write_config(tmp_path, f"port = {port}\n")
    code = main_mod.main(["--config", str(path)], elevated=lambda: False,
                         studio_factory=lambda cfg: object())
    assert code == 0
    assert seen == {"loop": True, "listener": True, "address": "127.0.0.1"}


def test_direct_access_listens_on_every_adapter(tmp_path, capsys):
    code, serve = start(write_config(tmp_path, "remote = true\n"))  # serve is a fake
    assert code == 0 and serve.calls[0]["host"] == "0.0.0.0"
    assert "https://0.0.0.0:8790" in capsys.readouterr().out
