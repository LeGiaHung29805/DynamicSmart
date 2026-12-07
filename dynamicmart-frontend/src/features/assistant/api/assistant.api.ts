import { getApiBaseUrl, getApiFallbackUrl } from "@/lib/api/config";

export type AssistantCitation = {
  source: string;
  title: string;
  excerpt: string;
  score: number;
};

export type AssistantProduct = {
  id?: string | null;
  slug?: string | null;
  variant_id?: string | null;
  sku?: string | null;
  name: string;
  detail?: string | null;
  url: string;
  image_url?: string | null;
  price?: number | null;
  compare_at_price?: number | null;
  discount_percentage?: number | null;
  stock_total: number;
  in_stock: boolean;
};

export type AssistantResponse = {
  reply: string;
  intent: string;
  query: string;
  products: AssistantProduct[];
  citations: AssistantCitation[];
  answer_mode?: "product" | "catalog_unavailable" | "extractive" | "generated" | "extractive_fallback" | "no_evidence" | "blocked";
};

export type AssistantHistoryTurn = {
  role: "user" | "assistant";
  content: string;
};

type StreamEvent =
  | { type: "token" | "replace"; content: string }
  | { type: "result" | "done"; data: AssistantResponse };

function assistantUrls(path: string): string[] {
  const baseUrl = getApiBaseUrl();
  const fallbackUrl = getApiFallbackUrl(baseUrl);
  return [
    `${baseUrl}${path}`,
    ...(fallbackUrl ? [`${fallbackUrl}${path}`] : []),
  ].filter((url, index, urls) => urls.indexOf(url) === index);
}

async function requestAssistant(path: string, accept: string, payload: object): Promise<Response> {
  let lastError: unknown;
  for (const url of assistantUrls(path)) {
    let response: Response;
    try {
      response = await fetch(url, {
        method: "POST",
        credentials: "omit",
        headers: {
          Accept: accept,
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
      });
    } catch (error) {
      lastError = error;
      continue;
    }
    if (response.ok && response.headers.get("content-type")?.includes(accept)) return response;
    lastError = new Error(`AI assistant HTTP ${response.status}`);
    await response.body?.cancel();
    if (![403, 404, 405].includes(response.status)) throw lastError;
  }
  throw lastError ?? new Error("Không thể kết nối AI Assistant.");
}

export const assistantApi = {
  ask: async (message: string, history: AssistantHistoryTurn[] = []): Promise<AssistantResponse> => {
    const payload = {
      tenant: "dynamicmart",
      message,
      products: [],
      history: history.slice(-10),
    };

    const response = await requestAssistant("/api/v1/assistant/chat", "application/json", payload);
    return (await response.json()) as AssistantResponse;
  },

  askStream: async (
    message: string,
    history: AssistantHistoryTurn[],
  ): Promise<AssistantResponse> => {
    const payload = { tenant: "dynamicmart", message, products: [], history: history.slice(-10) };
    const response = await requestAssistant("/api/v1/assistant/chat/stream", "application/x-ndjson", payload);
    if (!response.body) throw new Error("AI Assistant trả về nội dung rỗng.");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let result: AssistantResponse | undefined;

    const consume = (line: string) => {
      if (!line.trim()) return;
      const event = JSON.parse(line) as StreamEvent;
      if (event.type === "result" || event.type === "done") result = event.data;
    };

    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      lines.forEach(consume);
      if (done) break;
    }
    consume(buffer);
    if (!result) throw new Error("Luồng AI assistant kết thúc không hợp lệ.");
    return result;
  },
};

