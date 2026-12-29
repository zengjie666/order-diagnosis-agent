const scenarios = [
  { title: "查询订单物流", id: "202612240001", text: "查询订单 202612240001 的物流" },
  { title: "支付状态未更新", id: "202612240002", text: "订单 202612240002 已经付款了，为什么仍显示未支付？" },
  { title: "超时未发货", id: "202612240003", text: "订单 202612240003 已付款很久，为什么还没发货？" },
  { title: "费用金额不一致", id: "202612240004", text: "订单 202612240004 的实付金额和费用明细不一致，请排查" },
  { title: "页面展示异常", id: "202612240005", text: "订单 202612240005 页面状态展示不一致，请排查" },
  { title: "MQ 查询超时", id: "202612240006", text: "订单 202612240006 超时未发货，请排查" },
  { title: "MQ 无数据", id: "202612240007", text: "订单 202612240007 超时未发货，请排查" },
  { title: "MQ 投递失败", id: "202612240008", text: "订单 202612240008 超时未发货，请排查" },
  { title: "支付后状态流转失败", id: "202612240009", text: "订单 202612240009 已经付款成功，为什么订单仍显示未支付？" },
  { title: "履约消息投递失败", id: "202612240010", text: "订单 202612240010 支付超过 48 小时仍未发货，请排查履约问题" },
  { title: "履约消费异常", id: "202612240011", text: "订单 202612240011 已支付很久，超过承诺时间还没发货，帮我排查" },
  { title: "费用少计 5 元", id: "202612240012", text: "订单 202612240012 实付金额与费用明细合计不一致，请排查差额" },
  { title: "页面物流状态错误", id: "202612240013", text: "订单 202612240013 后台已发货，页面物流状态仍显示待发货，帮我排查" },
  { title: "费用多计 30 元", id: "202612240014", text: "订单 202612240014 实付 500 元，但费用明细合计 530 元，为什么不一致？" }
];

const messages = document.getElementById("messages");
const input = document.getElementById("message");
const send = document.getElementById("send");
const reset = document.getElementById("new-session");
const form = document.getElementById("chat-form");
let busy = false;
function makeSession() {
  return globalThis.crypto?.randomUUID?.() || "session-" + Date.now() + "-" + Math.random().toString(36).slice(2);
}
let sessionId = sessionStorage.getItem("diagnosis-session") || makeSession();
sessionStorage.setItem("diagnosis-session", sessionId);

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  return svg;
}
function scenarioIcon(scenario) {
  if (/费用|金额/.test(scenario.title)) return "coin";
  if (/支付|付款/.test(scenario.title)) return "coin";
  if (/超时|超时未/.test(scenario.title)) return "clock";
  if (/发货|物流|履约|MQ/.test(scenario.title)) return "truck";
  if (/页面/.test(scenario.title)) return "chat";
  return "box";
}
function scenarioContent(scenario) {
  const badge = element("span", "scenario-icon");
  badge.append(icon(scenarioIcon(scenario)));
  const label = element("span", "scenario-label");
  label.append(element("strong", "", scenario.title), element("small", "", scenario.id));
  return [badge, label];
}
function scrollDown() { messages.scrollTop = messages.scrollHeight; }
function choose(scenario) {
  if (busy) return;
  document.querySelectorAll(".scenario").forEach(button => {
    const selected = button.dataset.order === scenario.id;
    button.classList.toggle("selected", selected);
    button.setAttribute("aria-pressed", String(selected));
  });
  input.value = scenario.text;
  input.focus();
}
function welcome() {
  messages.replaceChildren(document.getElementById("welcome").content.cloneNode(true));
  const cards = messages.querySelector("#welcome-cards");
  for (const scenario of scenarios.slice(0, 4)) {
    const card = element("button", "suggestion");
    card.type = "button";
    const arrow = icon("arrow");
    arrow.classList.add("card-arrow");
    card.append(...scenarioContent(scenario), arrow);
    card.addEventListener("click", () => choose(scenario));
    cards.append(card);
  }
}
function addMessage(role, text, result) {
  messages.querySelector(".welcome")?.remove();
  const row = element("div", "message " + role);
  const avatar = element("div", "avatar", role === "user" ? "你" : role === "error" ? "!" : "");
  if (role === "assistant") {
    const image = element("img", "assistant-avatar");
    image.src = "/static/xiaoju-avatar.jpg";
    image.alt = "小橘";
    avatar.append(image);
  }
  const bubble = element("div", "bubble", text);
  if (result?.outcome === "handoff" && result.contact?.qr_url) {
    const card = element("div", "contact-card");
    card.append(element("strong", "", "联系 " + result.contact.name));
    const image = element("img", "contact-qr");
    image.src = result.contact.qr_url;
    image.alt = "飞书联系人 " + result.contact.name + " 的二维码";
    card.append(image, element("small", "", "使用飞书扫码添加联系人"));
    bubble.append(card);
  }
  if (result) {
    const details = element("details", "details");
    details.append(element("summary", "", "查看诊断信息 · " + (result.outcome || "完成")));
    const data = {
      task_id: result.task_id,
      intent: result.intent,
      report: result.report,
      evidence: result.evidence,
      trace: result.trace,
      prompt_versions: result.prompt_versions,
      termination_reason: result.termination_reason
    };
    details.append(element("pre", "", JSON.stringify(data, null, 2)));
    bubble.append(details);
  }
  row.append(avatar, bubble);
  messages.append(row);
  scrollDown();
  return row;
}

function createProgress(row) {
  const bubble = row.querySelector(".bubble");
  bubble.textContent = "";
  const panel = element("details", "progress-panel");
  panel.open = true;
  const summary = element("summary", "progress-summary");
  const title = element("span", "", "小橘正在排查");
  summary.append(icon("paw"), title);
  const list = element("ol", "progress-list");
  panel.append(summary, list);
  bubble.append(panel);
  const active = new Map();
  let count = 0;
  return {
    panel,
    update(event) {
      if (event.type !== "step" && event.type !== "tool") return;
      const key = event.type + ":" + (event.name || event.label);
      let item = active.get(key);
      if (!item || event.status === "running" || event.status === "cached") {
        item = element("li", "progress-item");
        const dot = element("span", "progress-dot");
        const content = element("div", "progress-content");
        content.append(element("span", "progress-label", event.label));
        item.append(dot, content);
        list.append(item);
        active.set(key, item);
        count++;
      }
      item.dataset.status = event.status;
      const content = item.querySelector(".progress-content");
      let detail = content.querySelector(".progress-detail");
      const text = event.detail || (event.status === "cached" ? "复用已查询结果" :
        event.status === "failed" ? "本步骤未完成" : "");
      if (text) {
        if (!detail) {
          detail = element("small", "progress-detail");
          content.append(detail);
        }
        detail.textContent = text;
      }
      scrollDown();
    },
    finish(failed = false) {
      title.textContent = (failed ? "排查过程未完成" : "排查过程") + (count ? " · " + count + " 项" : "");
      panel.classList.add(failed ? "progress-failed" : "progress-finished");
      panel.open = false;
    }
  };
}

async function readChatStream(response, progress) {
  if (!response.ok || !response.body) throw new Error("服务暂时不可用");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const {value, done} = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), {stream: !done});
      let end;
      while ((end = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        const data = frame.split("\n").find(line => line.startsWith("data: "));
        if (!data) continue;
        const event = JSON.parse(data.slice(6));
        if (event.type === "result") return event.result;
        if (event.type === "error") throw new Error(event.message || "诊断请求失败");
        progress.update(event);
      }
      if (done) throw new Error("连接提前结束，请重新查询任务状态");
    }
  } finally {
    reader.releaseLock();
  }
}
for (const scenario of scenarios) {
  const button = element("button", "scenario");
  button.type = "button";
  button.dataset.order = scenario.id;
  button.setAttribute("aria-pressed", "false");
  button.append(...scenarioContent(scenario));
  button.addEventListener("click", () => choose(scenario));
  document.getElementById("scenarios").append(button);
}
reset.addEventListener("click", () => {
  if (busy) return;
  sessionId = makeSession();
  sessionStorage.setItem("diagnosis-session", sessionId);
  input.value = "";
  document.querySelectorAll(".scenario").forEach(button => {
    button.classList.remove("selected");
    button.setAttribute("aria-pressed", "false");
  });
  welcome();
  input.focus();
});
input.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit();
  }
});
form.addEventListener("submit", async event => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text || busy) return;
  busy = true;
  send.disabled = reset.disabled = true;
  input.value = "";
  addMessage("user", text);
  const pending = addMessage("assistant", "小橘正在查询和分析，请稍候…");
  const progress = createProgress(pending);
  try {
    const response = await fetch("/api/chat/stream", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({session_id: sessionId, text})
    });
    const result = await readChatStream(response, progress);
    progress.finish();
    pending.remove();
    const completed = addMessage("assistant", result.answer || "没有返回文本。", result);
    completed.querySelector(".bubble").prepend(progress.panel);
  } catch (error) {
    progress.finish(true);
    pending.remove();
    const failed = addMessage("error", "请求失败：" + error.message);
    failed.querySelector(".bubble").prepend(progress.panel);
    input.value = text;
  } finally {
    busy = false;
    send.disabled = reset.disabled = false;
    input.focus();
  }
});
async function updateStatus() {
  const dot = document.getElementById("status-dot");
  const label = document.getElementById("status-text");
  try {
    const response = await fetch("/healthz");
    if (!response.ok) throw new Error("offline");
    dot.className = "online";
    label.textContent = "服务在线";
  } catch {
    dot.className = "offline";
    label.textContent = "服务离线";
  }
}
welcome();
updateStatus();
