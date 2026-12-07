<h1 align="center">DynamicMart</h1>
<p align="center"><strong>Nền tảng thương mại điện tử B2C đa ngành hàng</strong><br>
Storefront, trang quản trị và trợ lý mua sắm tiếng Việt dùng RAG.</p>

<p align="center">
  <a href="#tổng-quan">Tổng quan</a> ·
  <a href="#trải-nghiệm-sản-phẩm">Demo</a> ·
  <a href="#kiến-trúc-hệ-thống">Kiến trúc</a> ·
  <a href="#trợ-lý-mua-sắm-rag">Trợ lý RAG</a> ·
  <a href="#chạy-demo-local">Chạy demo</a>
</p>

## Tổng quan

DynamicMart mô phỏng cách một cửa hàng bán lẻ đa ngành vận hành, từ lúc khách chọn sản phẩm đến khi đội ngũ xử lý đơn hàng. Dự án có hai giao diện trong cùng ứng dụng web.

| Đối tượng | Luồng chính |
| --- | --- |
| **Khách mua hàng** | Tìm và lọc sản phẩm, chọn biến thể theo màu hoặc kích cỡ, áp dụng voucher, lấy báo giá giao hàng GHN và thanh toán bằng COD hoặc VNPay Sandbox. Khu vực tài khoản hỗ trợ theo dõi đơn, quản lý địa chỉ, danh sách yêu thích và đánh giá. |
| **Quản trị viên** | Quản lý danh mục, thuộc tính, sản phẩm và tồn kho theo SKU. Theo dõi khuyến mại, đơn hàng, giao dịch thanh toán, phản hồi khách và báo cáo bán hàng. |

Trợ lý mua sắm nằm ngay trong storefront. Khách có thể hỏi về chính sách đổi trả hoặc kiểm tra một mẫu sản phẩm cụ thể mà vẫn ở trong luồng mua hàng.

## Trải nghiệm sản phẩm

<p align="center">
  <a href="docs/media/catalog.webp"><img src="docs/media/catalog.webp" width="49%" alt="Danh mục điện tử của DynamicMart với bộ lọc, thẻ sản phẩm, giá và tình trạng còn hàng"></a>
  <a href="docs/media/product.webp"><img src="docs/media/product.webp" width="49%" alt="Trang Dynamic Phone Pro với lựa chọn màu đen, dung lượng 128 GB, giá và tồn theo SKU"></a>
</p>

*Ảnh từ bản demo local. Bên trái là danh mục điện tử. Bên phải là trang chi tiết Dynamic Phone Pro sau khi chọn bản đen 128 GB. Bấm vào ảnh để xem kích thước đầy đủ.*

<details>
<summary>Xem GIF duyệt danh mục và chọn biến thể</summary>

![GIF mở Dynamic Phone Pro từ danh mục điện tử, rồi đổi từ bản đen 128 GB sang bản xanh 256 GB để xem giá và tồn cập nhật](docs/media/shopping-demo.gif)

</details>

## Kiến trúc hệ thống

```mermaid
flowchart TB
    UI["Next.js<br/>Storefront · Quản trị"] --> GW["Spring Cloud Gateway MVC"]
    GW --> SHOP["Identity · Catalog · Cart"]
    GW --> ORD["Order · Payment"]
    GW --> OPS["Engagement · Notification · Reporting"]
    GW --> AI["FastAPI<br/>Trợ lý RAG"]
    AI -->|Giá và tồn theo SKU| SHOP
    AI --> RET["Qdrant · BM25 · Ollama"]
    SHOP --> DB[("PostgreSQL<br/>Dữ liệu theo dịch vụ")]
    ORD --> DB
    OPS --> DB
    ORD --> BUS["RabbitMQ"]
    BUS --> OPS

    classDef web fill:#d1fae5,stroke:#059669,color:#064e3b;
    classDef api fill:#dbeafe,stroke:#2563eb,color:#172554;
    classDef data fill:#fef3c7,stroke:#d97706,color:#78350f;
    classDef assistant fill:#ede9fe,stroke:#7c3aed,color:#3b0764;
    class UI web;
    class GW,SHOP,ORD,OPS api;
    class DB,BUS data;
    class AI,RET assistant;
```

### Frontend

Ứng dụng dùng **Next.js App Router** và **React** cho cả storefront lẫn trang quản trị `/admin`. Các trang như chi tiết sản phẩm tải dữ liệu ở server. Bộ lọc, chọn SKU, checkout và widget chat dùng Client Components để cập nhật giao diện khi khách thao tác. Mã theo nghiệp vụ nằm trong `src/features`. Từ trình duyệt, các yêu cầu `/api/*` dùng cùng origin với storefront và được Next.js chuyển đến Gateway.

| Công nghệ | Lý do sử dụng |
| --- | --- |
| **Next.js 16 · React 19** | Kết hợp trang sản phẩm render ở server với các phần tương tác phía trình duyệt. Tái sử dụng layout và component giữa hai khu vực. |
| **TypeScript** | Định kiểu payload API và trạng thái UI, đặc biệt ở các luồng nhiều dữ liệu như biến thể, giỏ hàng và thanh toán. |
| **Tailwind CSS 4** | Giữ hệ thống màu, khoảng cách và bố cục responsive nhất quán giữa storefront và trang quản trị. |

[Mã nguồn frontend](dynamicmart-frontend/) · [Cấu trúc các module giao diện](dynamicmart-frontend/src/features/README.md)

### Backend

Backend chia theo nghiệp vụ. **Identity** quản lý tài khoản và quyền. **Catalog** sở hữu danh mục, SKU, giá và tồn kho. **Cart** quản lý giỏ và voucher. **Order** điều phối checkout và trạng thái đơn. **Payment** xử lý COD, VNPay Sandbox và báo giá GHN. **Engagement**, **Notification** và **Reporting** phụ trách tương tác khách hàng, thông báo và báo cáo. AI Assistant chạy riêng dưới dạng dịch vụ Python.

Khi checkout, backend xác nhận giá và giữ tồn với Catalog, kiểm tra voucher với Cart, rồi lưu bản chụp đơn hàng. Order dùng Saga để giải phóng phần đã giữ khi một bước thất bại. Transactional Outbox lưu sự kiện cùng giao dịch dữ liệu để có thể phát lại qua RabbitMQ nếu bước gửi thất bại. Consumer dùng mã sự kiện để xử lý an toàn khi nhận lần nữa.

| Công nghệ | Lý do sử dụng |
| --- | --- |
| **Java 17 · Spring Boot · Spring Security** | Dùng transaction cho nghiệp vụ đơn và tồn kho, đồng thời áp dụng xác thực JWT và phân quyền ở API. |
| **Spring Cloud Gateway MVC** | Cung cấp một điểm truy cập HTTP cho frontend, định tuyến request theo dịch vụ và áp dụng chính sách truy cập tập trung. |
| **PostgreSQL · Flyway** | Lưu dữ liệu giao dịch và ràng buộc theo từng dịch vụ, với migration có phiên bản để tái lập schema ở các môi trường. |
| **RabbitMQ** | Tách việc phát thông báo và cập nhật báo cáo khỏi request đồng bộ của khách mua hàng. |

[API Gateway](api-gateway/) · [Danh sách dịch vụ](services/) · [Hợp đồng tích hợp](contracts/) · [Runbook Order Service](docs/ORDER_SERVICE_RUNBOOK.md)

## Trợ lý mua sắm RAG

Widget Next.js gửi câu hỏi tiếng Việt qua Gateway đến **FastAPI**. Trợ lý có hai đường lấy dữ liệu. Câu hỏi chính sách truy xuất tài liệu đã lập chỉ mục. Câu hỏi về mặt hàng truy vấn Catalog để lấy trạng thái mới nhất của biến thể.

<p align="center">
  <a href="docs/media/assistant-demo.gif"><img src="docs/media/assistant-demo.gif" width="660" alt="GIF trợ lý trả thẻ Dynamic Phone Pro có giá và tình trạng còn hàng, sau đó giải đáp thời hạn đổi trả 7 ngày"></a>
</p>

*GIF từ bản demo local, gồm tra cứu giá và tình trạng hàng của Dynamic Phone Pro, sau đó hỏi về thời hạn đổi trả.*

| Thành phần | Cách triển khai và lý do sử dụng |
| --- | --- |
| **Truy xuất chính sách** | Qdrant tìm đoạn liên quan theo embedding từ `qwen3-embedding:0.6b`. BM25 giữ độ khớp cho từ khóa, tên riêng và điều khoản. Reciprocal Rank Fusion hợp nhất hai bảng xếp hạng. Cross-encoder `bge-reranker-v2-m3` xếp hạng lại trong các trường hợp cần thêm độ chính xác. |
| **Tạo câu trả lời có nguồn** | FAQ trích xuất trực tiếp từ tài liệu. Với câu hỏi tổng hợp, `qwen3:1.7b` qua Ollama chọn câu nguồn theo JSON có cấu trúc. FastAPI xác thực lựa chọn trước khi trả lời và gắn file, mã đoạn cho từng khẳng định. Ollama cho phép tái lập demo với model chạy cục bộ. |
| **Giá và tồn theo biến thể** | Chỉ mục tìm ứng viên sản phẩm theo ngữ nghĩa. Ở mỗi lượt hỏi, Catalog cung cấp giá, khuyến mại và tồn khả dụng theo SKU. Thẻ sản phẩm dẫn tới biến thể đúng trên storefront. |
| **Guardrails và giám sát** | Assistant kiểm tra đầu vào, giới hạn thời gian chờ và số yêu cầu đồng thời. Khi model chat gián đoạn, hệ thống có thể trả đoạn trích có nguồn. Khi Catalog gián đoạn, chatbot báo chưa xác minh được giá và tồn. `/ready` kiểm tra phụ thuộc RAG, còn `/metrics` ghi nhận độ trễ, cache, fallback và yêu cầu bị chặn. |

Thử hỏi **“Thời hạn gửi yêu cầu đổi trả là bao lâu?”** để xem chính sách **7 ngày kể từ khi nhận hàng**. API trả thêm thông tin nguồn cho câu trả lời chính sách. Câu **“Áo thun Canvas QA màu đen size M còn hàng không?”** nằm trong bộ eval tích hợp, với biến thể đen hết hàng và biến thể trắng còn hàng.

### Đánh giá Assistant

| Phạm vi | Kết quả local | Tái lập |
| --- | --- | --- |
| RAG qua Gateway, Ollama và Qdrant Server | **24/24 ca đạt**, gồm **13/13** câu tìm đúng file nguồn kỳ vọng. P95 **2,94 giây** với request tuần tự sau lượt làm nóng. | [Eval RAG](services/ai-assistant-service/eval_chat.py) · [Bộ câu hỏi](services/ai-assistant-service/eval_cases.jsonl) |
| Tích hợp và giả lập lỗi dịch vụ | **20/20 ca đạt**, gồm hết hàng theo biến thể, giá hoặc tồn thay đổi giữa hai lượt, timeout và phục hồi khi dịch vụ phụ thuộc gián đoạn. | [Eval tích hợp](services/ai-assistant-service/eval_resilience.py) |
| Kiểm thử tự động Assistant | **46 ca đạt**, gồm cách ly dữ liệu theo tenant, guardrails, hợp đồng Catalog và ưu tiên chính sách hiện hành. | [Bộ test](services/ai-assistant-service/tests/) |

Các số liệu phản ánh lần chạy trên stack local cô lập. Kiểm thử tải trên staging vẫn cần được xác nhận trước khi phát hành.

[Kiến trúc và API của trợ lý](docs/ai-assistant-rag.md) · [Chạy Assistant và các bộ kiểm thử](services/ai-assistant-service/README.md) · [Kết quả từng ca](docs/ai-assistant-evaluation.json)

## Chạy demo local

1. Chuẩn bị **JDK 17**, **PostgreSQL** và **RabbitMQ**. Dùng các bản `.env.example` làm mẫu cho cấu hình riêng. Từ thư mục gốc chạy `.\run-backend.ps1`. Gateway mặc định ở cổng `8080`. Xem cách nạp dữ liệu và bật tích hợp ở [hướng dẫn seed local](docs/LOCAL_DEMO_SEED.md) và [cấu hình VNPay, GHN](docs/payment-providers-setup.md).

2. Chuẩn bị **Python 3.12**, **Docker Compose** và khởi động **Ollama**. Mở terminal tại thư mục gốc để chạy Assistant.

   ```powershell
   Set-Location services/ai-assistant-service
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ollama pull qwen3:1.7b
   ollama pull qwen3-embedding:0.6b
   docker compose up -d qdrant
   .\.venv\Scripts\python.exe run.py
   ```

   [Hướng dẫn cấu hình Assistant](services/ai-assistant-service/README.md) có các biến môi trường cho Ollama, Qdrant, Catalog và lệnh tải trước cross-encoder.

3. Chuẩn bị **Node.js 20.9 trở lên** và npm. Mở terminal khác tại thư mục gốc để khởi chạy frontend.

   ```powershell
   Set-Location dynamicmart-frontend
   if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
   npm ci
   npm run dev
   ```

   Mở `http://localhost:3000` cho storefront hoặc `/admin` cho khu vực quản trị. Chọn biểu tượng chat ở góc dưới của storefront để thử trợ lý. Nếu Gateway chạy ở cổng khác, sửa `API_GATEWAY_INTERNAL_URL` trong `.env.local` rồi khởi động lại Next.js.
