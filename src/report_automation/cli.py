import argparse
import os
import webbrowser
from datetime import date

from report_automation.draft_server import make_server
from report_automation.mailer import AlreadySent, load_mail_config, send_report_once, write_eml
from report_automation.renderers import data_load_terminal, data_streaming_html, data_streaming_terminal
from report_automation.reports.data_load import build_data_load_report
from report_automation.reports.data_streaming import build_data_streaming_report


def main(argv=None):
    """Entry point for data_load_report.py."""
    argparse.ArgumentParser(prog="data_load_report", description="Overnight data load report.").parse_args(argv)
    print(data_load_terminal.render(build_data_load_report()))
    return 0


def streaming_main(argv=None):
    """Entry point for data_streaming_report.py."""
    parser = argparse.ArgumentParser(prog="data_streaming_report", description="Data streaming health report.")
    parser.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="calendar day to report on (default: yesterday)")
    parser.add_argument("--no-open", action="store_true", help="don't open the HTML report in the browser")
    mail_group = parser.add_mutually_exclusive_group()
    mail_group.add_argument("--send", action="store_true", help="email the report through Outlook (config/email.json)")
    mail_group.add_argument("--draft", action="store_true", help="open the email in Outlook without sending")
    parser.add_argument("--force", action="store_true", help="with --send, resend even if this date's report was already emailed")
    args = parser.parse_args(argv)
    report = build_data_streaming_report(args.date)
    mail = load_mail_config()
    print(data_streaming_terminal.render(report))
    path = data_streaming_html.save(report, mail)
    print(f"\nHTML report saved: {path}")
    if args.send or args.draft:
        subject, body = data_streaming_html.mail_subject(report, mail), data_streaming_html.render_body(report)
        if args.send:
            try:
                send_report_once(mail, subject, body, report.window_start.date(), force=args.force)
                print("Email sent to " + "; ".join(mail["to"]))
            except AlreadySent as exc:
                print(f"Email skipped: {exc}")
        else:
            eml = write_eml(mail, subject, body, path.with_suffix(".eml"))
            os.startfile(eml)  # opens in the default mail app
            print(f"Email draft opened: {eml}")
    if not args.no_open and not (args.send or args.draft):
        serve_report(path, mail, data_streaming_html.mail_subject(report, mail), report.window_start.date())
    elif not args.no_open:
        webbrowser.open(path.as_uri())
    return 0


def serve_report(path, mail, subject, day):
    """Opens the report from a local server so its Email draft button can launch Outlook; Ctrl+C to stop."""
    try:
        server = make_server(path, mail, subject, day)
    except OSError:  # port busy (another run is serving): fall back to the plain file
        webbrowser.open(path.as_uri())
        return
    url = f"http://127.0.0.1:{server.server_port}/"
    webbrowser.open(url)
    print(f"Report open at {url} - the 'Email draft' button works while this window is running. Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
