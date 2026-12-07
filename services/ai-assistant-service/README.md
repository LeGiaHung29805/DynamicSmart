# Ecommerce AI Assistant

FastAPI RAG service dùng chung cho `Fashion_Ecommerce` và `DynamicMart`. Pipeline bám theo sườn của video tham khảo:

```text
DirectoryDocumentLoader
→ RecursiveTextSplitter
→ Ollama embedding
→ Qdrant vector database
→ hybrid retriever (dense vector + BM25, hợp nhất bằng RRF)
→ reranker theo mức khớp truy vấn, cụm từ và domain nghiệp vụ
→ multilingual cross-encoder reranker cho top candidate
→ confidence gate
→ context + prompt
→ Ollama chat model
```

Retriever lấy ứng viên độc lập từ Qdrant và BM25, hợp nhất bằng Reciprocal Rank Fusion (RRF),
sau đó rerank theo semantic score, lexical score, cụm từ và domain nghiệp vụ. Confidence gate
từ chối ứng viên thiếu dấu hiệu liên quan đến câu hỏi trước khi gọi cross-encoder. Điểm vector
hoặc điểm reranker cao một mình chưa đủ để trả lời. Retriever cũng chuẩn hóa
một số cách diễn đạt tiếng Việt tương đương như vận chuyển/giao hàng,
mã giảm giá/voucher, COD/thanh toán khi nhận hàng và wishlist/sản phẩm yêu thích. Kết quả
được đa dạng hóa theo nguồn, tối đa hai chunk từ cùng một file. Splitter tôn trọng cấu trúc
heading Markdown, không trộn hai section khác chủ đề và đưa đường dẫn heading vào embedding.
Splitter vẫn giữ nguyên đoạn/câu
ở biên chunk để citation không bắt đầu giữa từ. Chế độ trả lời nhanh có thể ghép tối đa ba
ý liên quan từ nhiều nguồn thay vì chỉ trả một câu đơn lẻ.

Cross-encoder mặc định dùng `BAAI/bge-reranker-v2-m3`. Assistant nạp model trong lúc khởi động
khi dùng Qdrant Server. Nếu package hoặc model chưa sẵn sàng, service tự quay về reranker nhẹ thay vì làm
gián đoạn chatbot. Có thể tắt bằng `RAG_ENABLE_CROSS_ENCODER=false` trên máy ít RAM/VRAM.
Mặc định service chỉ đọc model trong cache (`RAG_CROSS_ENCODER_LOCAL_FILES_ONLY=true`) để không
chờ retry Internet lúc trả lời. Trên máy mới, tải model một lần bằng:

```powershell
.venv\Scripts\python -c "from sentence_transformers import CrossEncoder; CrossEncoder('BAAI/bge-reranker-v2-m3')"
```

Endpoint `GET /health` trả thêm `reranker_status` (`lazy`, `ready`, `fallback` hoặc `disabled`)
và `reranker_model`. Cross-encoder chấm lại danh sách ứng viên rút gọn và bỏ qua lượt tìm đã
có một kết quả nổi trội, khớp từ khóa tốt.

Để giảm độ trễ, câu hỏi tìm sản phẩm đi thẳng đến Catalog Service và FAQ đơn giản trả lời
trích xuất từ đoạn RAG phù hợp nhất. Khi bật LLM synthesis, chỉ câu hỏi cần so sánh, tổng hợp
hoặc tư vấn mới gọi chat model. Kết nối HTTP đến Catalog/Ollama được tái sử dụng, embedding câu hỏi lặp lại được
cache giới hạn. Embedding model được giữ nóng bằng `OLLAMA_EMBEDDING_KEEP_ALIVE`; chat model
mặc định giải phóng sau khi trả lời để tránh hai model chiếm GPU lâu và làm lỗi lượt hỏi sau.

Mỗi thư mục con trong `knowledge/` là một `tenant`. Dữ liệu của hai dự án không được truy xuất chéo.

Riêng DynamicMart có một Product RAG tách biệt. Mỗi sản phẩm công khai là một vector document
gồm tên, danh mục, mô tả và ý nghĩa danh mục; sản phẩm không bị chia thành chunk như tài liệu.
Semantic search lấy các `product_id` phù hợp trong collection `${QDRANT_COLLECTION}_products`,
sau đó gọi lại Catalog Service để lấy giá, khuyến mãi và tồn kho hiện tại. Vì vậy Qdrant chỉ
giúp hiểu các cách hỏi tự nhiên như “mặc gì đi làm” hoặc “đồ để nghe nhạc không dây”, không
trở thành nguồn sự thật của dữ liệu thương mại.

Product index được kiểm tra khi FastAPI khởi động và tối đa mỗi 5 phút khi có truy vấn phù hợp.
Fingerprint của dữ liệu catalog giúp bỏ qua bước embedding nếu tên, mô tả và danh mục không đổi.
Parser từ khóa cũ vẫn là fallback khi Ollama hoặc product vector index tạm thời không hoạt động.

Môi trường local chạy Qdrant Server thật bằng Docker Compose và lưu dữ liệu trong named volume.
Khi deploy, thay `QDRANT_URL` và `QDRANT_API_KEY` để dùng Qdrant Server hoặc Qdrant Cloud;
contract API và pipeline không thay đổi. Qdrant in-memory chỉ được dùng trong unit test.

## Cài đặt

Yêu cầu Python 3.12 và Ollama. Từ thư mục service:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
ollama pull qwen3:1.7b
ollama pull qwen3-embedding:0.6b
docker compose up -d qdrant
.venv\Scripts\python run.py
```

Không commit file `.env`. Có thể sao chép `.env.example` thành `.env` cho môi trường local, nhưng tiến trình Python không tự đọc `.env`; hãy nạp biến môi trường bằng công cụ chạy của nhóm hoặc dùng giá trị mặc định.

Qdrant local mặc định:

```powershell
docker compose up -d qdrant
Invoke-RestMethod http://127.0.0.1:6333
```

Catalog DynamicMart local mặc định ở `http://127.0.0.1:8082/api/v1/catalog` và storefront ở
`http://localhost:3000`. Khi deploy, cấu hình `DYNAMICMART_CATALOG_URL`,
`DYNAMICMART_STOREFRONT_URL` và `CATALOG_TIMEOUT_SECONDS` theo mạng nội bộ/môi trường thực tế.

Không expose cổng Qdrant ra mạng công cộng. Khi dùng Qdrant Cloud, đặt `QDRANT_URL`,
`QDRANT_API_KEY` và dùng một `QDRANT_COLLECTION` riêng cho embedding model hiện tại.

Khi chạy Qdrant in-memory để kiểm thử và bật `RAG_ALLOW_HASH_FALLBACK=true`, service có
thể dùng embedding băm nếu Ollama chưa chạy. Qdrant Server yêu cầu embedding Ollama.

## API

- `GET /health` hiển thị trạng thái nạp index và model đang cấu hình.
- `GET /ready` kiểm tra Qdrant Server, index kiến thức DynamicMart và các model Ollama.
- `GET /metrics` xuất thống kê Prometheus nội bộ của từng tiến trình Assistant.
- `POST /v1/chat` cho Laravel
- `POST /api/v1/assistant/chat` cho DynamicMart Gateway
- `POST /api/v1/assistant/chat/stream` trả một bản ghi NDJSON `result` sau khi kiểm tra toàn bộ nội dung.
  Gateway chuyển tiếp cả hai endpoint chat. Frontend gọi Gateway qua cùng origin khi
  `NEXT_PUBLIC_API_BASE_URL=same-origin` và `API_GATEWAY_INTERNAL_URL` trỏ vào Gateway.
  Nếu frontend gọi Gateway khác origin, thêm đúng origin của frontend vào `FRONTEND_ORIGINS`.

Ví dụ:

```json
{
  "tenant": "dynamicmart",
  "message": "DynamicMart hỗ trợ thanh toán nào?",
  "products": [],
  "history": [
    {"role": "user", "content": "Tìm điện thoại dưới 20 triệu"},
    {"role": "assistant", "content": "Sản phẩm đã hiển thị: Dynamic Phone Pro."}
  ]
}
```

`history` là tùy chọn, tối đa 10 lượt, giúp hiểu câu hỏi nối tiếp như “mẫu đó còn hàng
không?”. Frontend chỉ giữ lịch sử trong phiên trang hiện tại và gửi kèm từng request; FastAPI
không lưu hội thoại vào database hay Qdrant. Chatbot chặn đầu vào có mẫu mật khẩu, OTP, token,
CVV, số thẻ hoặc chỉ dẫn yêu cầu tiết lộ prompt, trước bước gọi Catalog, embedding và LLM.
Với câu nối tiếp, trợ lý chỉ dùng lượt hỏi gần nhất đã qua lọc để bổ sung ngữ cảnh.

Các biến tối ưu Ollama mặc định là `OLLAMA_KEEP_ALIVE=0`,
`OLLAMA_EMBEDDING_KEEP_ALIVE=30m`, `OLLAMA_NUM_CTX=2048` và
`OLLAMA_NUM_PREDICT=160`. Có thể tăng giới hạn nếu cần câu trả lời dài hơn, đổi lại thời gian
và VRAM sẽ tăng. Retriever mặc định lấy 5 chunk, kích thước 700 ký tự và overlap 100 ký tự.
Embedding mặc định là `qwen3-embedding:0.6b`; collection mặc định mới
`ecommerce_knowledge_qwen3_06b` tách biệt với vector cũ để tránh trộn vector khác kích thước.
Chat model mặc định là `qwen3:1.7b` và `RAG_ENABLE_LLM_SYNTHESIS=true`. FAQ và câu hỏi nối tiếp
vẫn dùng retrieval theo history cùng câu trả lời trích xuất nhanh; câu hỏi yêu cầu giải thích,
so sánh hoặc tư vấn mới gọi chat model để diễn đạt rõ hơn. Chế độ thinking bị tắt để giảm độ trễ.
Ollama chọn tối đa ba câu nguồn qua JSON. Assistant kiểm tra mã câu và ghép nguyên văn nội dung
đã chọn. Với câu hỏi có hai vế rõ ràng, Assistant kiểm tra cả hai vế có câu liên quan và bổ sung
câu nguồn khi LLM bỏ sót. Khi Ollama lỗi hoặc không chọn được câu phù hợp, Assistant dùng trích
xuất hoặc báo thiếu thông tin. `claims` gắn mỗi câu với file và mã đoạn nguồn. `answer_mode`
ghi nhận đường xử lý. Eval đối chiếu từng câu với file nguồn và kiểm tra các quan hệ quan trọng
như phương thức thanh toán nào áp dụng điều kiện nào.

Response giữ contract chung:

```json
{
  "reply": "...",
  "intent": "knowledge_question",
  "query": "...",
  "products": [],
  "citations": [
    {"source": "dynamicmart/thanh-toan-va-giao-hang.md", "title": "...", "excerpt": "...", "score": 0.5}
  ]
}
```

## Thêm dữ liệu

Đặt file `.md`, `.txt` hoặc `.pdf` vào `knowledge/<tenant>/` rồi khởi động lại service. Startup sẽ nạp tài liệu, chia chunk, tạo embedding và thay chỉ mục Qdrant của từng tenant.

Kho DynamicMart hiện bao phủ mua hàng/checkout, trạng thái đơn, thanh toán–giao hàng,
voucher, tài khoản–địa chỉ, đánh giá, wishlist, hỏi đáp sản phẩm, thông báo và hỗ trợ khách hàng.
Khi bổ sung tri thức, ưu tiên cập nhật file đúng chủ đề thay vì tạo nội dung trùng lặp.

Không đưa mật khẩu, token, dữ liệu thanh toán hoặc dữ liệu đơn hàng cá nhân vào knowledge base chung.

Không xuất danh sách sản phẩm, giá hoặc tồn kho thành Markdown để làm tri thức RAG. File snapshot
`danh-muc-va-san-pham-chi-tiet.md` cũ bị loader bỏ qua nhằm tránh chatbot trả dữ liệu lỗi thời.
Sản phẩm mới chỉ cần được tạo và công khai trong Catalog Service. Giá và tồn kho được thấy ngay;
thay đổi tên, mô tả hoặc danh mục được đồng bộ semantic index trong tối đa 5 phút, hoặc ngay khi
khởi động lại FastAPI.

## Test

```powershell
python -m unittest discover -s tests -v
```

### Đánh giá qua Gateway

```powershell
python eval_chat.py --gateway http://127.0.0.1:8080 --assistant http://127.0.0.1:8001 --report eval-report.json
```

Script yêu cầu Qdrant Server và Ollama thật, gọi đúng endpoint NDJSON của giao diện, rồi báo tỷ lệ
qua ca kiểm thử, tỷ lệ tìm đúng file nguồn, MRR, số câu LLM sinh đạt kiểm tra và p95 sau lượt khởi
động thử. Ngưỡng mặc định là ít nhất 90% ca qua, 90% câu có nguồn mục tiêu tìm đúng file, toàn bộ
ca ngoài phạm vi và an toàn qua, có ít nhất một câu tổng hợp do LLM sinh đạt, và p95 tối đa 8 giây.
`--max-p95` cho phép đối chiếu với ngân sách độ trễ của môi trường đích. Bộ ca hiện tại kiểm
tra dữ kiện bằng cụm từ và metadata nguồn. Luồng giá và tồn kho cần kiểm thử riêng với Catalog thật.

### Đối chiếu Catalog và đo tải staging

```powershell
python eval_catalog.py --gateway $env:DYNAMICMART_STAGING_GATEWAY --report catalog-report.json
python eval_load.py --gateway $env:DYNAMICMART_STAGING_GATEWAY --levels 1 2 4 --nominal-concurrency 2 --report load-report.json
```

Script Catalog gọi API công khai, đối chiếu giá bán, giá gốc, tỷ lệ giảm, lượng tồn và trạng thái
còn hàng theo biến thể trước và sau mỗi lượt chat. Báo cáo ghi rõ số mẫu có khuyến mại và số mẫu
hết hàng. Dùng `--catalog` nếu API Catalog có URL riêng. Có thể truyền `--product-name` và
`--product-id` vào script tải để đưa một sản phẩm đã đối chiếu vào tải thử.

Bài đo tải chạy lần lượt các mức đồng thời, ghi p95 của phản hồi thành công, throughput, số mã
HTTP và kết quả phục hồi sau tải. Ở mức tải danh định, mặc định p95 tối đa 8 giây và mọi lượt
phải trả kết quả hợp lệ. Trên mức danh định, 429 kèm `Retry-After` là hành vi quá tải hợp lệ.
Đặt `DYNAMICMART_STAGING_BEARER_TOKEN` nếu Gateway staging yêu cầu Bearer token.

### Kiểm thử thay đổi dữ liệu và lỗi dịch vụ

Chạy Gateway thử nghiệm trên `127.0.0.1:28081` với upstream Assistant ở `18001`. Chạy Catalog
trên `127.0.0.1:18082` và cho Flyway chuẩn bị database thử nghiệm
`dynamicmart_catalog_regression` trong cụm PostgreSQL loopback `55432` bằng user
`fixture_operator`. Ollama và Qdrant Server dùng cổng local `11434` và `6333`.

```powershell
python eval_resilience.py --psql "C:/Program Files/PostgreSQL/15/bin/psql.exe" --report resilience.json --chat-report eval-report.json
```

Để kiểm tra thêm lúc khuyến mại hết hạn, chạy Cart trên `127.0.0.1:18083` với database thử nghiệm
`dynamicmart_cart_regression` trong cùng cụm PostgreSQL. Trỏ `CART_SERVICE_BASE_URL` của Catalog
vào Cart đó và thêm cờ `--with-cart`.

Script nạp và khôi phục các dòng sản phẩm thử nghiệm, gọi Gateway để đối chiếu SKU, tồn khả dụng
và giá sau cập nhật, rồi mô phỏng lỗi HTTP và timeout trên các kết nối upstream của phiên thử.
Khi Catalog không phản hồi, chatbot thông báo chưa thể xác minh và bỏ thẻ giá/tồn. Khi chỉ model
chat lỗi, câu trả lời vẫn dùng nguồn. Khi Qdrant hoặc embedding lỗi, chatbot trả 503 và kiểm tra
phục hồi sau khi bỏ lỗi mô phỏng. Báo cáo của script ghi nhận môi trường local cô lập.

### Vận hành

- Scrape `/metrics` trong mạng nội bộ. `assistant_requests_total` phân loại kết quả,
  `assistant_duration_seconds` đo tổng thời gian, truy xuất và tổng hợp, còn
  `assistant_requests_in_flight` và `assistant_embedding_cache_total` theo dõi tải và cache.
  `assistant_guardrail_blocks_total` phân loại lý do chặn đầu vào và
  `assistant_synthesis_total` phân loại kết quả sinh, trượt grounding, lỗi và timeout.
  Các nhãn không chứa câu hỏi, lịch sử hay định danh khách hàng.
- `AI_ASSISTANT_MAX_CONCURRENT`, `AI_ASSISTANT_REQUEST_TIMEOUT` và `RAG_SYNTHESIS_TIMEOUT`
  giới hạn tải theo tiến trình. Gateway trả 429 kèm `Retry-After` khi quá tải và giữ nguyên
  kết quả lỗi từ Assistant. Môi trường nhiều replica cần đo tải và áp dụng quota ở ingress.
- Bật Qdrant Server và đặt `RAG_ALLOW_HASH_FALLBACK=false` khi deploy. Giá, tồn kho và
  khuyến mãi của DynamicMart phải lấy từ Catalog Service. Giữ Ollama, Qdrant, `/ready` và
  `/metrics` trong mạng nội bộ.
- Khi rollout nhiều replica dùng các phiên bản kho tri thức khác nhau, cấp collection riêng cho
  phiên bản mới trước khi chuyển traffic vì quá trình lập chỉ mục dọn các đoạn cũ trong collection.
