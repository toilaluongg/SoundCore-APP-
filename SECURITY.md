# Bảo mật

## Báo lỗi

Hãy dùng **Security → Report a vulnerability** của repo này nếu mục đó hiện ra. Nếu không, mở một issue chỉ ghi rằng bạn cần liên hệ riêng. Đừng đăng chi tiết lỗ hổng, số sê-ri hay địa chỉ Bluetooth lên issue công khai.

## Ứng dụng tự bảo vệ thế nào

- Giao diện chạy qua một máy chủ chỉ nghe trên `127.0.0.1`; máy khác trong mạng không truy cập được.
- Mỗi lần chạy sinh một token ngẫu nhiên 256 bit. Địa chỉ mở cửa sổ chỉ chứa mã dùng một lần, hết hạn sau 2 phút, nên lịch sử trình duyệt không chứa token.
- Mọi yêu cầu điều khiển phải có đúng `Host` và token trong header riêng, nên trang web khác không điều khiển được tai nghe.
- CSP chỉ cho phép mã đi kèm ứng dụng; không tải gì từ bên ngoài.
- Đầu vào được kiểm tra theo danh sách cho phép trước khi gửi tới tai nghe.
- DLL hệ thống do ứng dụng gọi chỉ nạp từ System32. Không cần quyền quản trị.

## Dữ liệu

- Sân khấu và EQ theo bài đọc âm thanh Windows đang phát để tính phổ, chỉ khi bạn mở tính năng đó. Ứng dụng không dùng micro, không lưu và không gửi âm thanh đi.
- Tính năng đổi cảnh theo ứng dụng đọc tên tệp của ứng dụng đang dùng và chỉ giữ trong bộ nhớ, trừ ứng dụng bạn tự thêm vào quy tắc.
- Nhật ký nghe chỉ gồm số giây mỗi ngày theo từng chế độ, giữ 30 ngày.

## Giới hạn

Ứng dụng không chống được phần mềm độc hại đã chạy dưới chính tài khoản Windows của bạn. Bản tải về không có chữ ký riêng của dự án; hãy đối chiếu SHA-256 và chỉ tải từ trang Releases của repo này.
