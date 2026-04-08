# FPT Chat Statistics Tool

Công cụ thống kê lịch sử chat nhóm FPT Chat — phân tích ai request tài liệu gì, bao nhiêu lần, và xuất báo cáo dạng text hoặc Excel.

---

## Yêu cầu

- Python 3.9+
- Cài thư viện:

```bash
pip install -r requirements.txt
```

---

## Cài đặt nhanh

1. Sao chép file cấu hình mẫu:

```bash
cp config.example.json config.json
```

2. Mở `config.json` và điền token và group ID:

```json
{
  "token": "<fchat_ddtk token của bạn>",
  "group": "<group ID hoặc URL nhóm chat>"
}
```

3. (Tuỳ chọn) Chỉnh keywords trong `keywords.txt` — mỗi dòng một từ khoá nhận diện tin nhắn request tài liệu.

---

## Lấy token

1. Mở FPT Chat trên trình duyệt, đăng nhập.
2. Mở DevTools (F12) → tab **Application** → **Cookies** → `api-chat.fpt.com`.
3. Sao chép giá trị cookie `fchat_ddtk`.

---

## Lấy Group ID

Group ID là chuỗi 24 ký tự hex, tìm trong URL khi mở nhóm chat trên trình duyệt:

```
https://chat.fpt.com/group/687d9b9b805279fc03d25365
                                  ^^^^^^^^^^^^^^^^^^^^^^^^
```

Có thể paste URL đầy đủ vào `config.json` — tool tự trích ID.

---

## Sử dụng

### Chạy cơ bản (dùng config.json)

```bash
python fpt_chat_stats.py
```

### Lọc theo khoảng thời gian

```bash
# Từ 1/7/2025 đến nay
python fpt_chat_stats.py --from 2025-07-01

# Tháng 3/2026
python fpt_chat_stats.py --from 2026-03-01 --to 2026-03-31
```

### Xuất Excel

```bash
python fpt_chat_stats.py --excel report.xlsx
```

Excel gồm 3 sheet:

| Sheet | Nội dung |
|-------|----------|
| **Tổng hợp** | Pivot số request theo user × tháng, kèm Username |
| **Chi tiết** | Toàn bộ tin nhắn request theo thứ tự thời gian |
| **Tần suất tài liệu** | Mỗi URL được request bao nhiêu lần và bởi ai |

### Xuất cả text và Excel cùng lúc

```bash
python fpt_chat_stats.py --from 2026-01-01 --excel report.xlsx
```

### Output JSON

```bash
python fpt_chat_stats.py --format json
```

### Lưu raw data để phân tích offline

```bash
# Lưu toàn bộ messages xuống file
python fpt_chat_stats.py --save raw.json

# Phân tích từ file đã lưu (không cần token/internet)
python fpt_chat_stats.py --load raw.json --excel report.xlsx
```

---

## Tất cả tuỳ chọn

```
--config FILE      File config JSON (mặc định: config.json)
--token TOKEN      Token xác thực (ghi đè config)
--group GROUP      Group ID hoặc URL (ghi đè config)
--from YYYY-MM-DD  Chỉ thống kê từ ngày này
--to   YYYY-MM-DD  Chỉ thống kê đến ngày này
--format text|json Định dạng output (mặc định: text)
--excel FILE       Xuất báo cáo Excel .xlsx
--save FILE        Lưu raw messages ra JSON
--load FILE        Dùng file JSON thay vì gọi API
--limit N          Số tin nhắn mỗi trang API (mặc định: 50)
--api-url URL      Base URL API (mặc định: https://api-chat.fpt.com)
```

---

## Cấu hình keywords

File `keywords.txt` chứa các từ/cụm từ nhận diện tin nhắn là "request tài liệu". Mỗi dòng một keyword, dòng bắt đầu bằng `#` là comment:

```
# Nhờ tải tài liệu
nhờ
down giúp
download giúp
lấy giúp
nhờ anh
nhờ chị
```

Tin nhắn khớp keyword **hoặc** chứa link sẽ được đếm là request.

---

## Username / Account ID

Tool tự động trích username (VD: `KienDT2`) từ dữ liệu reaction trong lịch sử chat. Username xuất hiện trong:

- **Báo cáo text**: `Doan Trung Kien (KienDT2)`
- **Excel**: cột "Username" trong sheet Tổng hợp và Chi tiết

Người dùng chưa từng react vào tin nhắn nào sẽ không có username — hiển thị tên thường.

---

## Bảo mật

- `config.json` đã được thêm vào `.gitignore` — **không bao giờ commit file này**.
- Chỉ commit `config.example.json` (không chứa token thật).
- `keywords.txt` an toàn để commit.
