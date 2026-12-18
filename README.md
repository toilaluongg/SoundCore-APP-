# Liberty Control

Ứng dụng Windows 11 để điều khiển tai nghe **soundcore Liberty 4 Pro** (A3954), chạy ngay trên máy tính, không cần tài khoản và không cần điện thoại.

> Dự án cá nhân, không liên kết với Anker hay soundcore. Đã thử với firmware tai nghe 04.29 và hộp sạc 01.58.

**Các dòng Liberty khác chưa dùng được.** Ứng dụng chỉ nhận Liberty 4 Pro, vì vị trí dữ liệu và lệnh của đời khác có thể khác và gửi nhầm có thể chỉnh sai cài đặt tai nghe.

## Tải về và mở

1. Vào [Releases](../../releases/latest), tải `LibertyControl-1.0.0-windows-x64.zip`.
2. Nhấp phải vào tệp zip, chọn **Extract All** (Giải nén tất cả).
3. Mở thư mục vừa giải nén và nhấp đúp **Liberty Control.exe**.

Không phải cài đặt gì thêm. Cần Windows 11 64-bit, Microsoft Edge (có sẵn trên Windows) và tai nghe đã ghép với máy qua Bluetooth. Nếu không kết nối được, hãy đóng app soundcore trên điện thoại.

`Liberty Control.exe` là trình chạy Python chính thức được đổi tên, nên có biểu tượng Python và chữ ký của Python Software Foundation.

### Kiểm tra tệp tải về

So kết quả lệnh này với `SHA256SUMS.txt` trong cùng bản phát hành:

```powershell
Get-FileHash .\LibertyControl-1.0.0-windows-x64.zip -Algorithm SHA256
```

## Tính năng

- Chống ồn, xuyên âm, bình thường, máy bay; 5 mức chống ồn và 5 mức xuyên âm
- Equalizer 8 dải, 22 cấu hình có sẵn, lưu cấu hình riêng, HearID
- Thao tác chạm, âm thanh không gian, giới hạn âm lượng, hộp sạc, kết nối hai thiết bị
- Cảnh: đổi chế độ, EQ và âm thanh không gian bằng một lần bấm, theo giờ hoặc theo ứng dụng
- Nhạc dừng thì tự xuyên âm, chọn thời gian chờ từ 0 đến 10 giây
- Hẹn giờ ngủ, âm nền, dự đoán pin, nhật ký nghe
- EQ theo bài đang phát, dò EQ hợp gu, nghe thử mù A/B
- Sân khấu 3D toàn màn hình theo phổ nhạc

## Quyền riêng tư

Ứng dụng không kết nối Internet, không có quảng cáo hay thống kê. Cài đặt và nhật ký nghe nằm ở `%LOCALAPPDATA%\LibertyControl`; xóa thư mục đó là xóa hết. Chi tiết trong [SECURITY.md](SECURITY.md).

## Chạy từ mã nguồn

Cần Python 3.12 trở lên trên Windows, không cần cài thêm thư viện.

```powershell
pythonw "Liberty Control.pyw"
python -m unittest discover -s tests
python tools/build.py dist
```

## Giấy phép

Copyright (C) 2026 toilaluongg. Phát hành theo [GPL-3.0](LICENSE): bạn được dùng, sửa và chia sẻ, nhưng khi phát hành lại phải giữ dòng bản quyền này, ghi rõ phần đã sửa và công khai mã nguồn theo cùng giấy phép. Không được đóng mã hay xóa tên tác giả.

Định dạng giao thức tham khảo dự án [OpenSCQ30](https://github.com/Oppzippy/OpenSCQ30) (GPL-3.0). Bản tải về kèm Python, theo giấy phép trong `LICENSE-Python.txt`.
