#!/usr/bin/env python3
"""
FPT Chat Statistics Tool
Thống kê nội dung request từ lịch sử chat FPT Chat API.

Usage:
    python fpt_chat_stats.py                          # dùng config.json
    python fpt_chat_stats.py --token <t> --group <g>  # CLI trực tiếp
    python fpt_chat_stats.py --from 2026-03-01 --to 2026-03-31
    python fpt_chat_stats.py --format json
    python fpt_chat_stats.py --save raw.json
    python fpt_chat_stats.py --load raw.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, time, timezone

try:
    import requests
except ImportError:
    print("Thiếu thư viện 'requests'. Chạy: pip install requests", file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_keywords(path: str = "keywords.txt") -> list:
    """Đọc keywords từ file text (mỗi dòng 1 keyword, # là comment).
    Trả về [] nếu file không tồn tại."""
    if not os.path.exists(path):
        return []
    keywords = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                keywords.append(line)
    return keywords


def load_config(path: str) -> dict:
    """Đọc config JSON. Trả về {} nếu file không tồn tại."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        print(f"Error: config file '{path}' không hợp lệ: {e}", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def extract_group_id(value: str) -> str:
    """Trích group ID từ URL hoặc trả về nguyên nếu đã là ID."""
    match = re.search(r'([a-f0-9]{24})', value)
    return match.group(1) if match else value


def parse_dt(iso: str) -> datetime | None:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except Exception:
        return None


def parse_date_arg(value: str, end_of_day: bool = False) -> datetime:
    """Chuyển 'YYYY-MM-DD' thành datetime UTC có timezone."""
    try:
        d = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        print(f"Error: định dạng ngày không hợp lệ '{value}'. Dùng YYYY-MM-DD.", file=sys.stderr)
        sys.exit(1)
    t = time(23, 59, 59) if end_of_day else time(0, 0, 0)
    return datetime.combine(d, t, tzinfo=timezone.utc)


def build_session(token: str) -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    session.cookies.set("fchat_ddtk", token, domain="api-chat.fpt.com")
    return session


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

def fetch_page(session: requests.Session, base_url: str, group_id: str,
               limit: int, before_inc=None) -> dict:
    url = f"{base_url}/message-query/group/{group_id}/message"
    params: dict = {"limit": limit}
    if before_inc is not None:
        params["messageIdInc"] = before_inc
        params["cursorType"] = "PREVIOUS"
    resp = session.get(url, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json()


def fetch_all_messages(token: str, group_id: str,
                       base_url: str = "https://api-chat.fpt.com",
                       limit: int = 50,
                       date_from: datetime | None = None) -> list:
    """Lấy toàn bộ tin nhắn bằng cách phân trang ngược (oldest-first).

    API pagination: ?messageIdInc=<inc>&cursorType=PREVIOUS&limit=<n>
    Array trả về theo thứ tự tăng dần (index 0 = cũ nhất, index -1 = mới nhất).
    Cursor dùng messageIdInc của phần tử đầu tiên (cũ nhất) để lấy trang trước đó.
    Dừng sớm nếu trang hiện tại toàn bộ cũ hơn date_from.
    """
    session = build_session(token)
    all_messages = []
    before_inc = None
    page = 0

    print(f"[*] Fetching messages từ group {group_id} ...", file=sys.stderr)

    while True:
        page += 1
        data = fetch_page(session, base_url, group_id, limit, before_inc)
        regulars = data.get("regulars", [])

        if not regulars:
            break

        all_messages = regulars + all_messages
        fetched = len(regulars)
        oldest_dt = parse_dt(regulars[0].get("createdAt", ""))
        oldest_str = oldest_dt.strftime("%Y-%m-%d") if oldest_dt else "?"
        print(f"  Page {page}: +{fetched} messages (total: {len(all_messages)}, oldest: {oldest_str})", file=sys.stderr)

        if fetched < limit:
            break

        # Dừng sớm: trang này toàn cũ hơn date_from → không cần lấy thêm
        if date_from and oldest_dt and oldest_dt < date_from:
            print(f"  [✓] Đã đủ dữ liệu từ {date_from.strftime('%Y-%m-%d')}, dừng fetch.", file=sys.stderr)
            break

        # Cursor = messageIdInc của tin nhắn CŨ NHẤT trong trang (index 0)
        before_inc = regulars[0]["messageIdInc"]

    print(f"[✓] Tổng: {len(all_messages)} messages", file=sys.stderr)
    return all_messages


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def analyze(messages: list,
            date_from: datetime | None = None,
            date_to: datetime | None = None,
            request_keywords: list | None = None) -> dict:
    """
    Phân tích tin nhắn và trả về thống kê.

    - date_from / date_to : lọc theo khoảng thời gian (inclusive, UTC).
    - request_keywords    : danh sách keyword nhận diện request (case-insensitive substring).
                            Nếu rỗng, chỉ dùng link-based detection.
    """
    keywords = [kw.lower() for kw in (request_keywords or [])]

    stats = {
        "date_from": date_from,
        "date_to": date_to,
        "total": 0,
        "by_type": defaultdict(int),
        "by_month": defaultdict(int),
        "requests_by_month": defaultdict(int),
        "requesters": defaultdict(lambda: {"name": "", "user_id": "", "requests": [], "request_count": 0}),
        "file_senders": defaultdict(lambda: {"name": "", "user_id": "", "file_count": 0, "files": []}),
        "links": [],
        "files": [],
        "user_cache": {},  # user_id → {username, department}
    }

    for msg in messages:
        dt = parse_dt(msg.get("createdAt", ""))

        # ── Date range filter
        if date_from and dt and dt < date_from:
            continue
        if date_to and dt and dt > date_to:
            continue

        stats["total"] += 1
        mtype = msg.get("type", "UNKNOWN")
        stats["by_type"][mtype] += 1

        if dt:
            month_key = dt.strftime("%Y-%m")
            stats["by_month"][month_key] += 1

        user = msg.get("user") or {}
        uid = user.get("id", "")
        uname = user.get("displayName", "Unknown")
        metadata = msg.get("metadata") or {}
        content = msg.get("content") or ""

        # Build username cache from reaction user objects (only source with username field)
        for reaction in msg.get("reactions", []):
            ru = reaction.get("user") or {}
            ru_id = ru.get("id", "")
            if ru_id and ru_id not in stats["user_cache"]:
                stats["user_cache"][ru_id] = {
                    "username": ru.get("username", ""),
                    "department": ru.get("department", ""),
                }

        if mtype == "TEXT":
            links = metadata.get("links", [])
            has_links = bool(links)
            has_keyword = any(kw in content.lower() for kw in keywords)
            is_request = has_links or has_keyword

            if is_request:
                r = stats["requesters"][uid]
                r["name"] = uname
                r["user_id"] = uid
                r["request_count"] += 1
                if dt:
                    stats["requests_by_month"][month_key] += 1

                # Ghi nhận request message (kể cả không có link)
                req_entry = {
                    "user_id": uid,
                    "user": uname,
                    "content": content,
                    "date": msg.get("createdAt", ""),
                    "message_id": msg.get("id", ""),
                    "messageIdInc": msg.get("messageIdInc"),
                    "urls": [lnk.get("target", "") for lnk in links],
                }
                r["requests"].append(req_entry)

                # Ghi nhận từng link riêng lẻ (cho backward compat)
                for lnk in links:
                    entry = {
                        "user": uname,
                        "url": lnk.get("target", ""),
                        "content": content,
                        "date": msg.get("createdAt", ""),
                        "message_id": msg.get("id", ""),
                        "messageIdInc": msg.get("messageIdInc"),
                    }
                    stats["links"].append(entry)

        elif mtype == "FILE":
            fs = metadata.get("files", [])
            s = stats["file_senders"][uid]
            s["name"] = uname
            s["user_id"] = uid
            s["file_count"] += len(fs)
            for f in fs:
                entry = {
                    "name": f.get("name", ""),
                    "url": f.get("url", ""),
                    "size": f.get("size", 0),
                    "mimeType": f.get("mimeType", ""),
                    "sender": uname,
                    "date": msg.get("createdAt", ""),
                    "message_id": msg.get("id", ""),
                }
                s["files"].append(entry)
                stats["files"].append(entry)

    return stats


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def fmt_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 ** 2:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / 1024 ** 2:.1f} MB"


def fmt_date_range(date_from: datetime | None, date_to: datetime | None) -> str:
    if not date_from and not date_to:
        return "Toàn bộ lịch sử"
    from_str = date_from.strftime("%Y-%m-%d") if date_from else "..."
    to_str = date_to.strftime("%Y-%m-%d") if date_to else "..."
    return f"{from_str} → {to_str}"


def fmt_user(name: str, user_id: str, cache: dict) -> str:
    """Trả về 'DisplayName (username)' nếu có username trong cache, ngược lại 'DisplayName'."""
    username = cache.get(user_id, {}).get("username", "")
    return f"{name} ({username})" if username else name


def print_text_report(stats: dict) -> None:
    sep = "=" * 65

    print(sep)
    print("  FPT CHAT - BÁO CÁO THỐNG KÊ")
    print(sep)

    print(f"\n{'TỔNG QUAN':=<40}")
    print(f"  Khoảng thời gian       : {fmt_date_range(stats['date_from'], stats['date_to'])}")
    print(f"  Tổng tin nhắn          : {stats['total']}")
    for t, c in sorted(stats["by_type"].items()):
        print(f"    - {t:<20} : {c}")
    print(f"  Tổng request           : {sum(r['request_count'] for r in stats['requesters'].values())}")
    print(f"  Tổng link được request : {len(stats['links'])}")
    print(f"  Tổng file được gửi     : {len(stats['files'])}")

    print(f"\n{'NGƯỜI REQUEST TÀI LIỆU (theo số request)':=<40}")
    sorted_req = sorted(stats["requesters"].values(), key=lambda x: x["request_count"], reverse=True)
    if sorted_req:
        for r in sorted_req:
            total_urls = sum(len(req.get("urls", [])) for req in r["requests"])
            display = fmt_user(r["name"], r.get("user_id", ""), stats["user_cache"])
            print(f"  {display:<45} {r['request_count']:>4} requests  ({total_urls} links)")
    else:
        print("  (không có)")

    print(f"\n{'REQUEST THEO THÁNG':=<40}")
    if stats["requests_by_month"]:
        for month in sorted(stats["requests_by_month"].keys()):
            count = stats["requests_by_month"][month]
            bar = "█" * (count // 1 + 1)
            print(f"  {month}  {count:>4} requests  {bar}")
    else:
        print("  (không có)")

    print(f"\n{'NGƯỜI GỬI FILE':=<40}")
    sorted_fs = sorted(stats["file_senders"].values(), key=lambda x: x["file_count"], reverse=True)
    if sorted_fs:
        for s in sorted_fs:
            display = fmt_user(s["name"], s.get("user_id", ""), stats["user_cache"])
            print(f"  {display:<45} {s['file_count']:>4} files")
    else:
        print("  (không có)")

    print(f"\n{'THỐNG KÊ THEO THÁNG (tất cả tin nhắn)':=<40}")
    for month in sorted(stats["by_month"].keys()):
        bar = "█" * (stats["by_month"][month] // 5 + 1)
        print(f"  {month}  {stats['by_month'][month]:>4} msgs  {bar}")

    print(f"\n{'CHI TIẾT LINK ĐƯỢC REQUEST':=<40}")
    if stats["links"]:
        for i, lnk in enumerate(stats["links"], 1):
            dt = parse_dt(lnk["date"])
            date_str = dt.strftime("%Y-%m-%d") if dt else lnk["date"][:10]
            print(f"  {i:>3}. [{date_str}] {lnk['user']}")
            print(f"       {lnk['url']}")
    else:
        print("  (không có)")

    print(f"\n{'FILE ĐÃ ĐƯỢC GỬI':=<40}")
    if stats["files"]:
        for i, f in enumerate(stats["files"], 1):
            dt = parse_dt(f["date"])
            date_str = dt.strftime("%Y-%m-%d") if dt else f["date"][:10]
            size_str = fmt_size(f["size"])
            print(f"  {i:>3}. [{date_str}] {f['sender']}  ({size_str})")
            print(f"       {f['name']}")
    else:
        print("  (không có)")

    print(f"\n{sep}")


def print_json_report(stats: dict) -> None:
    def iso(dt: datetime | None) -> str | None:
        return dt.isoformat() if dt else None

    output = {
        "summary": {
            "date_range": {
                "from": iso(stats["date_from"]),
                "to": iso(stats["date_to"]),
            },
            "total_messages": stats["total"],
            "by_type": dict(stats["by_type"]),
            "total_requests": sum(r["request_count"] for r in stats["requesters"].values()),
            "total_links_requested": len(stats["links"]),
            "total_files_shared": len(stats["files"]),
        },
        "requests_by_month": dict(sorted(stats["requests_by_month"].items())),
        "requesters": [
            {
                "name": v["name"],
                "request_count": v["request_count"],
                "link_count": sum(len(req.get("urls", [])) for req in v["requests"]),
                "requests": v["requests"],
            }
            for v in sorted(stats["requesters"].values(), key=lambda x: x["request_count"], reverse=True)
        ],
        "file_senders": [
            {
                "name": v["name"],
                "file_count": v["file_count"],
            }
            for v in sorted(stats["file_senders"].values(), key=lambda x: x["file_count"], reverse=True)
        ],
        "by_month": dict(sorted(stats["by_month"].items())),
        "all_links": stats["links"],
        "all_files": stats["files"],
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------------------
# Excel export
# ---------------------------------------------------------------------------

def write_excel(stats: dict, path: str) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("Thiếu thư viện 'openpyxl'. Chạy: pip install openpyxl", file=sys.stderr)
        sys.exit(1)

    VN_TZ_OFFSET = 7 * 3600  # UTC+7

    def to_vn_str(iso: str) -> str:
        dt = parse_dt(iso)
        if not dt:
            return iso
        vn = datetime.fromtimestamp(dt.timestamp() + VN_TZ_OFFSET, tz=timezone.utc)
        return vn.strftime("%Y-%m-%d %H:%M:%S")

    wb = Workbook()

    # ── Sheet 1: Tổng hợp (pivot user × month) ──────────────────────────────
    ws1 = wb.active
    ws1.title = "Tổng hợp"

    requesters = stats["requesters"]
    user_cache = stats.get("user_cache", {})
    all_months = sorted(stats["requests_by_month"].keys())

    # Build per-user per-month counts from request entries (keyed by uid)
    user_month: dict = {}
    uid_to_name: dict = {}
    for uid, r in requesters.items():
        uname = r["name"]
        uid_to_name[uid] = uname
        if uid not in user_month:
            user_month[uid] = defaultdict(int)
        for req in r["requests"]:
            dt = parse_dt(req.get("date", ""))
            if dt:
                user_month[uid][dt.strftime("%Y-%m")] += 1

    # Sort users by total desc
    user_totals = {u: sum(user_month[u].values()) for u in user_month}
    sorted_users = sorted(user_totals, key=lambda u: user_totals[u], reverse=True)

    header = ["Người dùng", "Username"] + all_months + ["Tổng"]
    ws1.append(header)

    # Style header row
    header_font = Font(bold=True)
    header_fill = PatternFill("solid", fgColor="D9E1F2")
    for cell in ws1[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    for uid in sorted_users:
        uname = uid_to_name[uid]
        username = user_cache.get(uid, {}).get("username", "")
        row = [uname, username]
        total = 0
        for month in all_months:
            count = user_month[uid].get(month, 0)
            row.append(count)
            total += count
        row.append(total)
        ws1.append(row)

    ws1.freeze_panes = "A2"

    # Auto-width
    for col_idx, col_cells in enumerate(ws1.columns, 1):
        max_len = max((len(str(c.value or "")) for c in col_cells), default=8)
        ws1.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 4, 30)

    # ── Sheet 2: Chi tiết (one row per request message) ──────────────────────
    ws2 = wb.create_sheet("Chi tiết")

    detail_header = ["STT", "Ngày giờ (UTC+7)", "Người dùng", "Username", "Nội dung", "Links"]
    ws2.append(detail_header)

    for cell in ws2[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9E1F2")
        cell.alignment = Alignment(horizontal="center")

    # Collect all request messages, sort by date asc
    all_requests = []
    for r in requesters.values():
        for req in r["requests"]:
            all_requests.append(req)
    all_requests.sort(key=lambda x: x.get("date", ""))

    for i, req in enumerate(all_requests, 1):
        req_uid = req.get("user_id", "")
        req_username = user_cache.get(req_uid, {}).get("username", "")
        ws2.append([
            i,
            to_vn_str(req.get("date", "")),
            req.get("user", ""),
            req_username,
            req.get("content", ""),
            ", ".join(req.get("urls", [])),
        ])

    ws2.freeze_panes = "A2"

    # Auto-width (cap content/links columns)
    col_widths = [6, 22, 25, 18, 60, 80]
    for col_idx, width in enumerate(col_widths, 1):
        ws2.column_dimensions[get_column_letter(col_idx)].width = width

    # Wrap text for Nội dung column (now column 5)
    for row in ws2.iter_rows(min_row=2, min_col=5, max_col=5):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True)

    # ── Sheet 3: Tần suất tài liệu (URL frequency) ───────────────────────────
    ws3 = wb.create_sheet("Tần suất tài liệu")

    freq_header = ["STT", "URL", "Số lần request", "Người request"]
    ws3.append(freq_header)

    for cell in ws3[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9E1F2")
        cell.alignment = Alignment(horizontal="center")

    # Group links by URL
    url_stats: dict = {}
    for lnk in stats["links"]:
        url = lnk.get("url", "")
        if not url:
            continue
        if url not in url_stats:
            url_stats[url] = {"count": 0, "requesters": set()}
        url_stats[url]["count"] += 1
        url_stats[url]["requesters"].add(lnk.get("user", ""))

    # Sort by count descending
    sorted_urls = sorted(url_stats.items(), key=lambda x: x[1]["count"], reverse=True)

    for i, (url, data) in enumerate(sorted_urls, 1):
        ws3.append([
            i,
            url,
            data["count"],
            ", ".join(sorted(data["requesters"])),
        ])

    ws3.freeze_panes = "A2"

    # Auto-width: URL column capped at 80
    url_col_max = max((len(url) for url in url_stats), default=20)
    ws3.column_dimensions["A"].width = 6
    ws3.column_dimensions["B"].width = min(url_col_max + 4, 80)
    ws3.column_dimensions["C"].width = 16
    ws3.column_dimensions["D"].width = 40

    wb.save(path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    # ── Bước 1: đọc --config trước (parse riêng để biết path)
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--config", default="config.json")
    pre_args, _ = pre.parse_known_args()
    cfg = load_config(pre_args.config)

    # ── Bước 2: build parser đầy đủ
    parser = argparse.ArgumentParser(
        description="FPT Chat Statistics Tool – thống kê lịch sử chat group",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ví dụ:
  # Dùng config.json (không cần pass token/group)
  python fpt_chat_stats.py

  # CLI trực tiếp
  python fpt_chat_stats.py --token <token> --group 687d9b9b805279fc03d25365

  # Lọc theo tháng 3/2026
  python fpt_chat_stats.py --from 2026-03-01 --to 2026-03-31

  # Output JSON
  python fpt_chat_stats.py --format json

  # Lưu raw và phân tích offline
  python fpt_chat_stats.py --save raw.json
  python fpt_chat_stats.py --load raw.json
        """,
    )
    parser.add_argument("--config", default="config.json",
                        help="Đường dẫn file config JSON (mặc định: config.json)")
    parser.add_argument("--token", default=None,
                        help="Token xác thực (fchat_ddtk). Ưu tiên hơn config file.")
    parser.add_argument("--group", default=None,
                        help="Group ID (24 ký tự hex) hoặc URL chat group.")
    parser.add_argument("--api-url", default=None,
                        help="Base URL của API (mặc định: https://api-chat.fpt.com)")
    parser.add_argument("--limit", type=int, default=50,
                        help="Số tin nhắn mỗi lần gọi API (mặc định: 50)")
    parser.add_argument("--from", dest="date_from", default=None, metavar="YYYY-MM-DD",
                        help="Chỉ thống kê từ ngày này (inclusive)")
    parser.add_argument("--to", dest="date_to", default=None, metavar="YYYY-MM-DD",
                        help="Chỉ thống kê đến ngày này (inclusive)")
    parser.add_argument("--format", choices=["text", "json"], default="text",
                        help="Định dạng output: text (mặc định) hoặc json")
    parser.add_argument("--save", metavar="FILE",
                        help="Lưu toàn bộ raw messages ra file JSON")
    parser.add_argument("--load", metavar="FILE",
                        help="Dùng file JSON đã lưu thay vì gọi API (offline)")
    parser.add_argument("--excel", metavar="FILE",
                        help="Xuất báo cáo Excel (.xlsx) với sheet Tổng hợp và Chi tiết")

    args = parser.parse_args()

    # ── Merge: CLI > config file > built-in defaults
    token    = args.token    or cfg.get("token")
    group    = args.group    or cfg.get("group")
    api_url  = args.api_url  or cfg.get("api_url", "https://api-chat.fpt.com")

    # Keywords: keywords.txt > config.json["request_keywords"] > []
    kw_from_file = load_keywords("keywords.txt")
    if kw_from_file:
        keywords = kw_from_file
        print(f"[*] Loaded {len(keywords)} keywords từ keywords.txt", file=sys.stderr)
    else:
        keywords = cfg.get("request_keywords", [])

    # ── Validate bắt buộc (chỉ khi cần gọi API)
    if not args.load:
        if not token:
            print("Error: --token là bắt buộc (hoặc set 'token' trong config.json)", file=sys.stderr)
            sys.exit(1)
        if not group:
            print("Error: --group là bắt buộc (hoặc set 'group' trong config.json)", file=sys.stderr)
            sys.exit(1)

    # ── Parse date range
    date_from = parse_date_arg(args.date_from, end_of_day=False) if args.date_from else None
    date_to   = parse_date_arg(args.date_to,   end_of_day=True)  if args.date_to   else None

    # ── Lấy messages
    if args.load:
        print(f"[*] Loading từ file: {args.load}", file=sys.stderr)
        with open(args.load, encoding="utf-8") as f:
            messages = json.load(f)
        print(f"[✓] Loaded {len(messages)} messages", file=sys.stderr)
    else:
        group_id = extract_group_id(group)
        messages = fetch_all_messages(
            token=token,
            group_id=group_id,
            base_url=api_url,
            limit=args.limit,
            date_from=date_from,
        )

    # ── Lưu raw nếu cần (trước khi filter)
    if args.save:
        with open(args.save, "w", encoding="utf-8") as f:
            json.dump(messages, f, ensure_ascii=False, indent=2)
        print(f"[✓] Đã lưu raw messages → {args.save}", file=sys.stderr)

    # ── Phân tích và in báo cáo
    stats = analyze(messages, date_from=date_from, date_to=date_to, request_keywords=keywords)

    if args.format == "json":
        print_json_report(stats)
    else:
        print_text_report(stats)

    if args.excel:
        write_excel(stats, args.excel)
        print(f"[✓] Đã xuất Excel → {args.excel}", file=sys.stderr)


if __name__ == "__main__":
    main()
