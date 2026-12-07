<h1 align="center">DynamicMart</h1>
<p align="center"><strong>Nền tảng bán lẻ trực tuyến đa ngành</strong><br>
Từ khám phá sản phẩm đến vận hành đơn hàng, với trợ lý mua sắm tiếng Việt dùng RAG.</p>

<p align="center">
  <a href="#tổng-quan">Tổng quan</a> ·
  <a href="#demo-sản-phẩm">Demo</a> ·
  <a href="#kiến-trúc-và-công-nghệ">Kiến trúc</a> ·
  <a href="#trợ-lý-mua-sắm-rag">Trợ lý RAG</a> ·
  <a href="#chạy-local">Chạy local</a>
</p>

## Tổng quan

DynamicMart là ứng dụng thương mại điện tử B2C cho một cửa hàng đa ngành. Người mua có thể tìm sản phẩm theo danh mục và thuộc tính, chọn biến thể, áp dụng voucher, lấy báo giá giao hàng từ GHN và thanh toán bằng COD hoặc VNPay Sandbox. Sau khi đặt hàng, khu vực tài khoản hỗ trợ theo dõi đơn, quản lý địa chỉ và đánh giá sản phẩm.

Trang quản trị `/admin` phục vụ công việc vận hành hàng ngày, gồm quản lý danh mục, sản phẩm và tồn kho theo SKU, thiết lập khuyến mại, xử lý đơn, theo dõi thanh toán, phản hồi khách và xem báo cáo. Trợ lý mua sắm tích hợp trong storefront giúp khách tìm mặt hàng và giải đáp chính sách ngay khi đang duyệt sản phẩm.

## Demo sản phẩm

<p align="center">
  <a href="docs/media/catalog.webp"><img src="docs/media/catalog.webp" width="68%" alt="Danh mục điện tử trên desktop với tìm kiếm, bộ lọc, giá và tình trạng hàng"></a>
  <a href="docs/media/product-mobile.webp"><img src="docs/media/product-mobile.webp" width="23%" alt="Trang Dynamic Phone Pro trên mobile, hiển thị giá và bộ chọn màu"></a>
</p>

*Danh mục trên desktop và chi tiết sản phẩm trên mobile. Hình ảnh được chụp từ ứng dụng chạy local.*

<details>
<summary>Xem GIF chọn biến thể trên storefront</summary>

![Duyệt danh mục điện tử, mở Dynamic Phone Pro, chọn bản đen 128 GB rồi chuyển sang bản xanh 256 GB](docs/media/shopping-demo.gif)

Chuyển biến thể làm thay đổi SKU, giá và số lượng khả dụng hiển thị trên trang. [Ảnh chi tiết trên desktop](docs/media/product.webp)

</details>

## Kiến trúc và công nghệ

```mermaid
flowchart TB
    WEB["Next.js<br/>Storefront · Quản trị"] --> GW["Spring Cloud Gateway MVC"]
    GW --> ID["Identity"]
    GW --> CAT["Catalog · Cart"]
    GW --> ORDER["Order · Payment"]
    GW --> OPS["Engagement · Notification · Reporting"]
    GW --> AI["FastAPI · Trợ lý RAG"]
    AI -->|Tra cứu giá và tồn| CAT
    AI --> Q["Qdrant · BM25 · Ollama"]
    ID --> PG[("PostgreSQL<br/>Dữ liệu theo dịch vụ")]
    CAT --> PG
    ORDER --> PG
    OPS --> PG
    ORDER --> MQ["RabbitMQ"]
    MQ --> OPS

    classDef frontend fill:#d1fae5,stroke:#059669,color:#064e3b;
    classDef service fill:#dbeafe,stroke:#2563eb,color:#172554;
    classDef data fill:#fef3c7,stroke:#d97706,color:#78350f;
    classDef rag fill:#ede9fe,stroke:#7c3aed,color:#3b0764;
    class WEB frontend;
    class GW,ID,CAT,ORDER,OPS service;
    class PG,MQ data;
    class AI,Q rag;
```

### Frontend

| Công nghệ | Vai trò trong DynamicMart |
| --- | --- |
| **Next.js 16 App Router · React 19** | Trang chi tiết sản phẩm lấy dữ liệu ở server để hiển thị nội dung khi tải trang. Client Components xử lý bộ chọn biến thể, thao tác giỏ hàng, checkout và chat. Storefront và admin có layout riêng trong cùng ứng dụng. |
| **TypeScript** | Định kiểu dữ liệu từ API và trạng thái giao diện, giúp theo dõi các trường SKU, tổng tiền và trạng thái thanh toán qua nhiều bước checkout. |
| **Tailwind CSS 4** | Dùng chung hệ thống màu, khoảng cách và breakpoint cho storefront responsive và các màn hình quản trị. |

Các module nghiệp vụ nằm trong `src/features`. Trình duyệt gọi `/api/*` cùng origin, sau đó Next.js chuyển tiếp các yêu cầu đến Gateway. [Mã nguồn frontend](dynamicmart-frontend/) · [Cách tổ chức module](dynamicmart-frontend/src/features/README.md)

### Backend

| Công nghệ | Vai trò trong DynamicMart |
| --- | --- |
| **Java 17 · Spring Boot** | Tách nghiệp vụ thành các dịch vụ có ranh giới dữ liệu rõ ràng. Catalog quản lý sản phẩm, giá và tồn. Cart quản lý giỏ và voucher. Order điều phối checkout. Payment xử lý thanh toán và báo giá GHN. |
| **Spring Cloud Gateway MVC · Spring Security** | Định tuyến HTTP từ web qua một điểm vào. Identity cấp JWT, còn chính sách bảo mật giới hạn quyền trên các API dành cho khách, quản trị và dịch vụ nội bộ. |
| **PostgreSQL · Flyway** | Lưu dữ liệu giao dịch theo từng dịch vụ. Flyway quản lý phiên bản schema để tái lập cơ sở dữ liệu giữa các môi trường. |
| **RabbitMQ · Transactional Outbox** | Lưu sự kiện cùng giao dịch trước khi gửi. Các consumer xử lý thông báo và dữ liệu báo cáo ngoài luồng request của khách, với cơ chế chống xử lý trùng khi nhận lại sự kiện. |

Trong checkout, Order điều phối giữ tồn với Catalog, kiểm tra voucher với Cart và lưu thông tin đơn tại thời điểm đặt. Saga gọi bước bù trừ để giải phóng tài nguyên đã giữ nếu một bước thất bại. [API Gateway](api-gateway/) · [Danh sách dịch vụ](services/) · [Hợp đồng tích hợp](contracts/) · [Runbook Order](docs/ORDER_SERVICE_RUNBOOK.md)

## Trợ lý mua sắm RAG

Widget gửi câu hỏi tiếng Việt qua Spring Cloud Gateway đến **FastAPI**. Truy xuất tài liệu phục vụ các câu hỏi chính sách. Dữ liệu giá, khuyến mại và tồn kho được đọc từ Catalog ở thời điểm hỏi.

<p align="center">
  <a href="docs/media/assistant-demo.gif"><img src="docs/media/assistant-demo.gif" width="420" alt="Trợ lý giải đáp thời hạn đổi trả 7 ngày rồi trả thẻ Dynamic Phone Pro với giá và tình trạng còn hàng"></a>
</p>

*Hai lượt hỏi từ widget local. API của lượt đổi trả trả kèm nguồn `chinh-sach-doi-tra.md`. Lượt tìm theo tên hiển thị thẻ sản phẩm lấy từ Catalog.*

| Thành phần | Cách triển khai |
| --- | --- |
| **Truy xuất và xếp hạng** | Qdrant tìm đoạn gần nghĩa bằng embedding `qwen3-embedding:0.6b`, còn BM25 giữ độ khớp cho từ khóa và điều khoản. Reciprocal Rank Fusion kết hợp hai kết quả. Cross-encoder `bge-reranker-v2-m3` chấm lại các ứng viên khi cần. Truy xuất áp dụng bộ lọc tenant. |
| **Trả lời có căn cứ** | FAQ trích xuất từ tài liệu. Câu cần tổng hợp dùng Ollama chạy `qwen3:1.7b` để chọn câu nguồn. FastAPI kiểm tra lựa chọn và gắn file, mã đoạn theo từng khẳng định trong phản hồi API. |
| **Tra cứu thương mại** | Chỉ mục ngữ nghĩa xác định sản phẩm ứng viên. Catalog cung cấp giá, khuyến mại và tồn khả dụng. Luồng truy vấn biến thể kiểm tra SKU hoặc thuộc tính trước khi trả giá và tồn tương ứng. |
| **Guardrails và vận hành** | Kiểm tra đầu vào, giới hạn đồng thời và thời gian chờ. Khi model lỗi, Assistant có thể trả đoạn trích đã truy xuất. Khi Catalog lỗi, hệ thống báo chưa xác minh được giá và tồn. `/ready` kiểm tra phụ thuộc RAG, còn `/metrics` theo dõi độ trễ, cache, fallback và yêu cầu bị chặn. |

### Kết quả eval local

| Bộ kiểm thử | Kết quả đã ghi nhận | Tái lập |
| --- | --- | --- |
| RAG qua Gateway, Ollama và Qdrant Server | **24/24 ca đạt**, **13/13** câu có nguồn kỳ vọng tìm đúng file. P95 **2,94 giây** với yêu cầu tuần tự sau lượt làm nóng. | [Script eval](services/ai-assistant-service/eval_chat.py) · [Bộ câu hỏi](services/ai-assistant-service/eval_cases.jsonl) |
| Tích hợp và giả lập lỗi dịch vụ | **20/20 ca đạt**, gồm hết hàng theo biến thể, đổi giá hoặc tồn giữa hai lượt hỏi, timeout và phục hồi dịch vụ. | [Script eval tích hợp](services/ai-assistant-service/eval_resilience.py) |
| Kiểm thử tự động | **46 ca đạt**, gồm cách ly tenant, guardrails, hợp đồng Catalog và chính sách đổi trả hiện hành. | [Bộ test](services/ai-assistant-service/tests/) |

Phép đo dùng môi trường local cô lập. Trạng thái phát hành còn phụ thuộc vào kiểm thử tải trên staging.

[Kiến trúc và API chatbot](docs/ai-assistant-rag.md) · [Hướng dẫn Assistant](services/ai-assistant-service/README.md) · [Kết quả từng ca](docs/ai-assistant-evaluation.json)

## Chạy local

1. **Backend.** Chuẩn bị JDK 17, PostgreSQL và RabbitMQ. Tạo cấu hình từ các bản `.env.example`, nạp dữ liệu demo và chạy `.\run-backend.ps1` ở thư mục gốc. Gateway mặc định ở cổng `8080`. [Nạp dữ liệu demo](docs/LOCAL_DEMO_SEED.md) · [Thiết lập VNPay và GHN](docs/payment-providers-setup.md)
2. **Assistant.** Khởi động Ollama và Docker, rồi chạy các lệnh sau từ thư mục gốc với Python 3.12.

   ```powershell
   Set-Location services/ai-assistant-service
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ollama pull qwen3:1.7b
   ollama pull qwen3-embedding:0.6b
   docker compose up -d qdrant
   .\.venv\Scripts\python.exe run.py
   ```

   [Cấu hình dịch vụ và tải trước reranker](services/ai-assistant-service/README.md)

3. **Frontend.** Dùng Node.js 20.9 trở lên và mở một terminal khác tại thư mục gốc.

   ```powershell
   Set-Location dynamicmart-frontend
   if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
   npm ci
   npm run dev
   ```

   Mở `http://localhost:3000` để xem storefront, `/admin` để vào trang quản trị, hoặc nút chat ở góc storefront để thử trợ lý. Cập nhật `API_GATEWAY_INTERNAL_URL` trong `.env.local` nếu Gateway dùng cổng khác.
