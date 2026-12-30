import argparse

from .protection import (
    AccessStopped,
    Visit,
    access_dir,
    blocked_domains,
    set_pause,
    site_lock,
)
from .records import associate, local_status, origin, record_path
from .sessions import forget_login, login_session
from .workflow import run


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode",
        choices=[
            "inspect",
            "profile",
            "forget",
            "register",
            "pause",
            "resume",
            "status",
            "link",
            "verify",
            "forget-login",
        ],
    )
    parser.add_argument("--source-url", action="append", default=[])
    parser.add_argument("--url", default="")
    parser.add_argument("--event", default="")
    parser.add_argument("--date", default="")
    parser.add_argument("--chat", action="store_true")
    parser.add_argument("--selected", action="store_true", help="用户已明确选定这一场")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--remember-login", action="store_true")
    group.add_argument("--private", action="store_true")
    args = parser.parse_args()
    if args.mode not in {"profile", "forget"}:
        try:
            origin(args.url)
        except ValueError:
            parser.error("请指定公开 HTTPS 网址")
    if args.mode == "forget-login":
        try:
            print(forget_login(args.url))
        except (AccessStopped, OSError):
            print("清除失败，请先关闭本网站的专用窗口。")
        return
    if args.mode in {"pause", "resume"}:
        print(set_pause(args.url, args.mode == "pause"))
        return
    if args.mode in {"inspect", "register", "verify"} and not args.selected:
        print("请先让用户选定单场活动，未联网。")
        return
    if args.mode in {"verify", "status", "register", "link"}:
        from datetime import date

        try:
            if args.mode == "register" and (
                not args.event.strip() or date.fromisoformat(args.date) < date.today()
            ):
                raise ValueError
            args.date = date.fromisoformat(args.date).isoformat()
        except ValueError:
            parser.error("需要活动名和未过期的日期 YYYY-MM-DD")
        if args.mode == "link" and not args.source_url:
            parser.error("需要已核实的来源链接")
        try:
            if args.source_url and args.mode in {"register", "link"}:
                access_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
                with site_lock("registration-index"):
                    associate(
                        args.url,
                        args.source_url,
                        args.date,
                        historical=args.mode == "link",
                    )
            record = record_path(args.url, args.date)
        except (OSError, ValueError, AccessStopped):
            print("无法安全关联，检查链接、现有记录和本地索引。未继续报名。")
            return
        if args.mode == "link":
            print("本机已关联 · " + local_status(record))
            return
        if args.mode == "status" or (args.mode == "verify" and not record.exists()):
            print(local_status(record))
            return
        if args.mode == "register" and record.exists():
            print("已有提交记录，停止重复提交 · " + local_status(record))
            return
    try:
        if args.mode in {"inspect", "register", "verify"}:
            Visit(args.url, args.mode).preflight()
        from playwright.sync_api import Error, sync_playwright

        flags = ["--disable-background-networking", "--dns-prefetch-disable"]
        domains = blocked_domains()
        if domains:
            rules = [
                rule
                for d in domains
                for rule in ("MAP " + d + " ~NOTFOUND", "MAP *." + d + " ~NOTFOUND")
            ]
            flags.append("--host-resolver-rules=" + ", ".join(rules))
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(
                    channel="chrome", headless=args.mode == "inspect", args=flags
                )
            except Error:
                browser = pw.chromium.launch(
                    headless=args.mode == "inspect", args=flags
                )
            session = (
                login_session(
                    pw.chromium, flags, args.url, args.remember_login, args.private
                )
                if args.mode in {"register", "verify"}
                else None
            )
            print(
                run(
                    browser,
                    args.mode,
                    args.url,
                    args.event,
                    args.date,
                    args.chat,
                    session,
                )
            )
            browser.close()
    except AccessStopped as exc:
        print(str(exc))
    except ImportError:
        print("需要 Python Playwright 和可用的 Chrome 或 Chromium")
    except Exception:  # noqa: BLE001 - redact credential store and browser errors
        print("操作中断，请人工核对平台状态，不要重复提交。")


if __name__ == "__main__":
    main()
