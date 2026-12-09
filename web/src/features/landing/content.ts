// Everything the landing page says, in one place so the copy is easy to review and change.
// Keep it true: what is measured says how, what is not available is listed as not available.

export const NAV = [
  { href: "#platform", label: "Platform" },
  { href: "#architecture", label: "Architecture" },
  { href: "#deployment", label: "Deployment" },
  { href: "#security", label: "Security" },
  { href: "#developers", label: "Developers" },
  { href: "#mcp", label: "MCP" },
  { href: "#faq", label: "FAQ" },
] as const;

export const ASSURANCES = ["Self-hosted", "No inbound ports on GPU servers", "Prompts never stored", "OpenAI-compatible API"] as const;

export const METRICS = [
  { value: "0.75 s", label: "to wake a sleeping model", note: true },
  { value: "1.3 GB", label: "of GPU memory held while asleep, down from 17.7 GB", note: true },
  { value: "0", label: "inbound ports opened on your GPU servers", note: false },
  { value: "1", label: "API endpoint for every model", note: false },
] as const;

export const MEASURED = "Measured in our cloud test: gpt-oss-20b, vLLM 0.10.1, one RTX 4090 (24 GB). Results depend on the model and the hardware.";

export const CONSOLE_MODELS = [
  { name: "gpt-oss-20b", server: "gpu-01", gpus: "0, 1", state: "awake", load: 74 },
  { name: "qwen3-vl-8b", server: "gpu-01", gpus: "0", state: "asleep", load: 6 },
  { name: "embeddings", server: "gpu-02", gpus: "0", state: "awake", load: 41 },
  { name: "summarizer", server: "gpu-02", gpus: "1", state: "waking", load: 22 },
  { name: "code-assist", server: "gpu-02", gpus: "1", state: "asleep", load: 6 },
] as const;

export const PLATFORM_TABS = [
  {
    id: "scheduling",
    label: "Scheduling",
    title: "Many models, a fixed number of GPUs",
    text: "The scheduler decides which model is awake. Idle models sleep, and a request for a sleeping model waits while it is woken.",
    points: [
      "Models that share a GPU are never awake together",
      "Running requests finish before a model is put to sleep",
      "Priority per model decides who goes first",
      "Turn length, queue timeout and optional preemption are set by admins",
    ],
  },
  {
    id: "operations",
    label: "Server operations",
    title: "Run your GPU servers from one console",
    text: "Each server runs a small agent that connects out to Wakeful. Check a machine before you use it, then manage its model containers from the browser.",
    points: [
      "One command to connect a server",
      "Verify checks GPUs, driver, Docker, memory and disk, with fixes",
      "Create, start, stop and restart vLLM containers",
      "Read container logs and live GPU, RAM and disk figures",
    ],
  },
  {
    id: "access",
    label: "Access and usage",
    title: "Give every team its own key, and see what they use",
    text: "Applications call one endpoint with an API key. Administrators decide what each key may reach and can see how much it is used.",
    points: [
      "Keys limited to chosen models and a request rate",
      "Requests and tokens per key and per model, by day",
      "Administrator and viewer roles",
      "An audit trail of changes",
    ],
  },
  {
    id: "reliability",
    label: "Reliability",
    title: "Problems are explained, not just reported",
    text: "A model that is not ready says why. Wakeful restarts crashed containers a limited number of times and tells you when it gives up.",
    points: [
      "“Starting” and “down” are shown apart, with the reason",
      "Automatic restart of crashed containers, with a limit",
      "Webhook alerts, for example to Slack",
      "A second router process waits and takes over if the first stops",
    ],
  },
] as const;

export type PlatformTab = (typeof PLATFORM_TABS)[number]["id"];

export const VERIFY_EXAMPLE = [
  { level: "pass", title: "NVIDIA GPUs that nvidia-smi can read", detail: "2 GPUs found." },
  { level: "pass", title: "NVIDIA driver 570 or newer", detail: "Driver 570, CUDA 12.8." },
  { level: "fail", title: "Docker has the NVIDIA runtime", detail: "Install the NVIDIA Container Toolkit, then restart Docker." },
  { level: "warn", title: "Free space for the model cache", detail: "Only 32 GB free. Free up space or use a larger disk." },
] as const;

export const SWAP_EXAMPLE = [
  { who: "summarizer", state: "awake", text: "Answering a request on GPU 1" },
  { who: "code-assist", state: "waiting", text: "A request arrives for the same GPU" },
  { who: "summarizer", state: "sleeping", text: "Finishes its running requests, then sleeps" },
  { who: "code-assist", state: "awake", text: "Wakes and answers the waiting request" },
] as const;

export const KEY_EXAMPLE = [
  { label: "support-assistant", models: "gpt-oss-20b", limit: "120/min", tokens: "1.8M" },
  { label: "research-team", models: "All models", limit: "None", tokens: "640K" },
  { label: "ci-pipeline", models: "embeddings", limit: "30/min", tokens: "92K" },
] as const;

export const EVENT_EXAMPLE = [
  { time: "10:42:07", kind: "wake", text: "gpt-oss-20b woke in 0.8 s" },
  { time: "10:41:52", kind: "sleep", text: "qwen3-vl-8b put to sleep after 10 min idle" },
  { time: "10:18:30", kind: "restart", text: "embeddings restarted automatically" },
  { time: "10:18:11", kind: "down", text: "embeddings down: not enough free GPU memory" },
] as const;

export const DEPLOY_STEPS = [
  { title: "Install Wakeful", text: "Run the router and dashboard on a machine you control, with PostgreSQL." },
  { title: "Connect GPU servers", text: "Add each server in the console and run its one-line install command on the machine." },
  { title: "Verify and add models", text: "Check the server, then create vLLM containers or register the ones you already run." },
  { title: "Point applications at it", text: "Create API keys and change the base URL in your OpenAI-compatible clients." },
] as const;

export const SECURITY_GROUPS = [
  {
    title: "Network",
    items: [
      "GPU servers need no inbound port: the agent connects out over an encrypted WebSocket",
      "Containers created from the console are published on 127.0.0.1 only",
      "The agent touches only containers it created, from allow-listed images",
    ],
  },
  {
    title: "Identity and access",
    items: [
      "No default account; argon2id password hashing, 12 characters or more",
      "Account lockout and per-address sign-in limits",
      "Administrator and viewer roles; the last administrator cannot be removed",
      "API keys are shown once, stored hashed, scoped, rate limited and revocable",
      "Assistants use separate read-only tokens that cannot call a model or change anything",
    ],
  },
  {
    title: "Data",
    items: [
      "Prompts and answers are never stored",
      "Request records hold model, status, timing and token counts",
      "A model container’s own key, if you add one, is stored to call it and never returned or logged",
    ],
  },
  {
    title: "Web and audit",
    items: [
      "HttpOnly, Secure, SameSite=Strict sessions with CSRF protection",
      "Strict Content-Security-Policy, HSTS, no framing",
      "Changes are recorded in an audit trail kept for 365 days by default",
    ],
  },
] as const;

export const API_NOTES = [
  { title: "Drop-in", text: "OpenAI-compatible clients and SDKs work by changing the base URL and key." },
  { title: "Patient", text: "A request for a sleeping model waits for it to wake, then streams the answer as usual." },
  { title: "Predictable", text: "Temporary failures answer 503 with Retry-After; rate limits answer 429." },
] as const;

export const MCP_EXAMPLE = [
  { ask: "Is gpu-02 ready for another model?", tool: "check_server", answer: "Not yet. Docker there has no NVIDIA runtime. Install the NVIDIA Container Toolkit, then restart Docker." },
  { ask: "Which models are asleep right now?", tool: "get_status", answer: "Two: qwen3-vl-8b and code-assist. summarizer is waking." },
  { ask: "Which key used the most tokens this week?", tool: "get_usage", answer: "support-assistant, with 1.8M tokens." },
] as const;

export const MCP_POINTS = [
  "Built into Wakeful: nothing to install, just an address and a token",
  "Read-only: nothing can be started, stopped or changed through it",
  "Its own revocable tokens, separate from the API keys that call models",
  "No access to people, API keys, the audit trail or container logs",
] as const;

export const MCP_NOTE = "Whatever the assistant reads is sent to the model behind it, so connect only an assistant that is allowed to see it.";

export const USE_CASES = [
  { title: "Regulated organisations", text: "Keep models and requests on hardware you control, with named keys and an audit trail." },
  { title: "System integrators", text: "Deliver on-premise AI systems that serve several models from the GPUs in the box." },
  { title: "Universities and research labs", text: "Share a small number of cards across many projects and models." },
  { title: "AI product teams", text: "Serve occasional models without keeping a GPU reserved for each one." },
] as const;

// The titles are the headings of docs/REQUIREMENTS.md; a test keeps them the same.
export const NEEDS = [
  { title: "NVIDIA GPUs that nvidia-smi can read", text: "Tested on Ada and Blackwell cards." },
  { title: "NVIDIA driver 570 or newer", text: "What the vLLM image Wakeful starts was tested with." },
  { title: "Docker, with the NVIDIA container runtime", text: "Models run in containers." },
  { title: "The vLLM image", text: "Downloaded the first time it is needed." },
  { title: "RAM at least as large as the GPU memory", text: "Sleeping models keep their weights there." },
  { title: "At least 50 GB free for the model cache", text: "One model is often 10 to 40 GB." },
  { title: "A way out to Hugging Face", text: "Where models are downloaded from." },
  { title: "No inbound ports", text: "The agent connects out." },
] as const;

export const NOT_BUILT = [
  "Single sign-on (SAML or OIDC)",
  "Downloading the audit trail",
  "Plans, invoices and self-service sign-up",
  "Making changes through an assistant (MCP only reads)",
  "Choosing a server for a model automatically",
  "Sharing the load between two routers (a second one only waits to take over)",
] as const;

export const PARTNER = {
  email: "sanjaykumarreddymanyam@gmail.com",
  subject: "Wakeful design partner",
  get: ["Help installing it on your own GPU server", "A direct line to the person building it", "A say in what gets built next"],
  ask: ["A GPU server and a couple of models you would really use", "Feedback each week while you try it"],
} as const;

export const FAQ = [
  {
    q: "Is this a cloud service?",
    a: "Wakeful is software you run yourself, with PostgreSQL, and you connect your own GPU machines to it. Prompts pass through your router, so they go where you put it.",
  },
  {
    q: "Does it create or download models?",
    a: "On a server with the Wakeful agent, yes: choose “Create and register” and Wakeful starts a vLLM container there (the vLLM image and the model files download on first use) and registers it. Without an agent it shows the exact docker command to start one yourself, with sleep mode enabled. The agent only manages containers it created.",
  },
  {
    q: "Do I have to open a port on my GPU server?",
    a: "No. The agent connects out to Wakeful over an encrypted WebSocket and keeps it open, so the server needs no open port, certificate or web-server rule. Wakeful sends its commands, and your programs' requests, back down that connection.",
  },
  {
    q: "How fast is a wake-up?",
    a: "About 0.75 seconds for the model we measured (gpt-oss-20b, vLLM 0.10.1, one RTX 4090, weights kept in CPU memory). Larger models and slower machines take longer, and a model that has to swap with another one adds the time to put that one to sleep.",
  },
  {
    q: "Can I run more models than fit on the GPU?",
    a: "Yes, if they take turns. Models that share a GPU are never awake together. A sleeping model keeps its weights in the server’s RAM, so RAM limits how many can sleep at once.",
  },
  {
    q: "Are my prompts stored?",
    a: "No. The router records which model was called, the status, how long it took, how long it waited and the token counts. Prompts and answers are never written down.",
  },
  {
    q: "Can an AI assistant work with it?",
    a: "Yes, to read. Wakeful is an MCP server at /api/mcp: with an access token an assistant can report model states, check a server, and summarise usage and events. It cannot change anything.",
  },
  {
    q: "Do the model containers need an API key?",
    a: "Only if you start them with one. A container bound to 127.0.0.1 can go without. If you do give a model a key, Wakeful stores it in its database so it can call the container; it is never shown again, logged or put in the audit trail.",
  },
] as const;

// The limits page. Say what is measured and how; say plainly what is not verified or not built.
export const LIMIT_GROUPS = [
  {
    title: "What it works with",
    items: [
      { title: "vLLM and NVIDIA GPUs only", text: "Models run as vLLM containers on NVIDIA cards. Other engines and AMD GPUs are not supported." },
      { title: "A patched vLLM 0.10 image", text: "Sleeping a model while requests were cancelled crashed stock vLLM 0.10.1, so Wakeful starts a patched 0.10.x image. NVIDIA driver 570 cannot run vLLM 0.17 or newer, so newer versions need a newer driver first." },
      { title: "Models are placed by hand", text: "You choose the server and GPUs for each model. There is no automatic placement, no copies of one model on several GPUs and no autoscaling." },
    ],
  },
  {
    title: "Capacity",
    items: [
      { title: "CPU memory is the real limit", text: "A sleeping model keeps its weights in the server’s RAM. In our test it took about twice the model’s weights plus 3 GiB, and kept that even while awake. A server can only keep as many models asleep as its RAM holds." },
      { title: "One awake model per GPU", text: "Models that share a GPU take turns. A request for a sleeping model waits until the awake one has finished its running requests, and is turned away if the wait passes the queue timeout (120 seconds by default)." },
      { title: "A woken model starts with a cold cache", text: "Sleeping discards the model’s KV cache, so the first requests after a wake do not reuse earlier prompts. How much that costs depends on your traffic." },
    ],
  },
  {
    title: "What is measured, and what is not",
    items: [
      { title: "Timings come from small tests", text: "The 0.75 second wake is one model (gpt-oss-20b) on one RTX 4090. Larger models and slower machines take longer, and a swap adds the time to put the other model to sleep." },
      { title: "Not verified yet", text: "Sleeping one model that is split across two GPUs (tensor parallel 2), the newest NVIDIA generation, and very large models. Try them in a pilot before you rely on them." },
    ],
  },
  {
    title: "Running Wakeful itself",
    items: [
      { title: "One router at a time", text: "A second router only waits to take over if the first stops. Two routers do not share the load." },
      { title: "You operate it", text: "Wakeful is software you run, with PostgreSQL. Backups, upgrades and the servers it runs on are yours." },
    ],
  },
] as const;
