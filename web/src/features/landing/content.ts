// Everything the landing page says, in one place so the copy is easy to review and change.
// Keep it true: what is measured says how, what is not built is listed as not built.

export const TICKER = [
  "Wake on demand",
  "Self-hosted",
  "One endpoint",
  "No inbound ports",
  "Shared GPUs",
  "Sleep when idle",
  "Verify a server",
  "Containers from the browser",
  "OpenAI compatible",
  "Priority models",
  "Prompts never stored",
];

export const FACTS = [
  { value: "≈ 1 s", label: "to wake a sleeping model" },
  { value: "≈ 1.3 GB", label: "of GPU memory while it sleeps" },
  { value: "0", label: "inbound ports on your GPU servers" },
] as const;

export const STEPS = [
  {
    no: "01",
    title: "Connect a GPU server",
    text: "Run one command on the machine. Its agent connects out to Wakeful, so there is no open port, certificate or firewall rule to set up.",
  },
  {
    no: "02",
    title: "Verify it",
    text: "One button checks the GPUs, driver, Docker, memory and disk, and says in plain words what to fix before a model runs there.",
  },
  {
    no: "03",
    title: "Add your models",
    text: "Create a vLLM container from the dashboard (the image downloads itself, sleep mode is already on), or register one you already run.",
  },
  {
    no: "04",
    title: "Call one endpoint",
    text: "Programs use a single OpenAI-compatible address and an API key. A sleeping model wakes when asked, and idle ones go back to sleep on their own.",
  },
] as const;

export const CONNECT_STEPS = [
  { title: "Add the server", text: "Give it a name and say how many GPUs it has. Press “Connect agent” and a connection token is created." },
  { title: "Paste one command", text: "Run it on the GPU machine. It needs Docker and the NVIDIA container toolkit." },
  { title: "Watch it connect", text: "The dashboard shows the server as connected, with its GPUs, memory and disk." },
] as const;

export const VERIFY_EXAMPLE = [
  { level: "pass", title: "NVIDIA GPUs that nvidia-smi can read", detail: "2 GPUs found.", fix: null },
  { level: "pass", title: "NVIDIA driver 570 or newer", detail: "Driver 570, CUDA 12.8.", fix: null },
  { level: "fail", title: "Docker has the NVIDIA runtime", detail: "Containers cannot use the GPUs.", fix: "Install the NVIDIA Container Toolkit, then restart Docker." },
  { level: "warn", title: "Free space for the model cache", detail: "Only 32 GB free.", fix: "Free up space or use a larger disk." },
] as const;

export const TRUST = [
  {
    icon: "server",
    title: "Nothing to open",
    text: "The agent on a GPU server dials out to Wakeful over an encrypted WebSocket. Wakeful’s calls travel back down that connection.",
  },
  {
    icon: "shield",
    title: "Prompts are never stored",
    text: "Wakeful records which model was called, the status, timing and token counts. Prompts and answers are not written down.",
  },
  {
    icon: "key",
    title: "You decide who calls",
    text: "A key for each program or person: limit it to certain models, cap its requests per minute, revoke it at once. Changes are audited.",
  },
] as const;

export type IconName = "bolt" | "layers" | "gauge" | "plug" | "key" | "chart" | "shield" | "sliders" | "server" | "box" | "pulse";

export const FEATURES: readonly { icon: IconName; title: string; text: string }[] = [
  {
    icon: "bolt",
    title: "Wake on demand",
    text: "A request for a sleeping model wakes it and waits, so callers see a slower first answer instead of an error.",
  },
  {
    icon: "layers",
    title: "Shared GPUs, no clashes",
    text: "Models that need the same GPU are never loaded together. The router drains one, sleeps it, then wakes the other.",
  },
  {
    icon: "box",
    title: "Containers from the browser",
    text: "Create, start, stop and restart vLLM containers on your servers, and read their logs, without signing in to the machine.",
  },
  {
    icon: "pulse",
    title: "Know why it is not ready",
    text: "A model that is still loading says “starting”. One that failed says why in plain words, such as not enough free GPU memory.",
  },
  {
    icon: "sliders",
    title: "Recovers and tells you",
    text: "A crashed container is restarted a limited number of times. A webhook, for example to Slack, tells you when a model stays down.",
  },
  {
    icon: "gauge",
    title: "Priority models",
    text: "Mark a model as more important. When models are waiting for the same GPU, it goes first.",
  },
  {
    icon: "plug",
    title: "OpenAI compatible",
    text: "Existing clients and SDKs work by changing the base URL. Streaming responses pass straight through.",
  },
  {
    icon: "chart",
    title: "History you can read",
    text: "Requests, errors, latency, queue wait, tokens per key, and every wake and sleep, per model and per time window.",
  },
];

export const AUDIENCE = [
  { title: "Teams with data rules", text: "A few GPUs of your own, and data that has to stay on machines you control." },
  { title: "Integrators", text: "People who deliver on-premise AI machines and want customers to run several models on them." },
  { title: "Universities and labs", text: "Many people and many models sharing a small number of cards." },
  { title: "Small AI teams", text: "Fit more models on the GPUs you rent by letting the quiet ones sleep." },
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
    a: "About a second for the model we measured (gpt-oss-20b, vLLM 0.10.1, one RTX 4090, weights kept in CPU memory). Larger models and slower machines take longer, and a model that has to swap with another one adds the time to put that one to sleep.",
  },
  {
    q: "Can I run more models than fit on the GPU?",
    a: "Yes, if they take turns. Models that share a GPU are never awake together. A sleeping model keeps its weights in the server’s RAM, so RAM limits how many can sleep at once.",
  },
  {
    q: "What if two models need the same GPU?",
    a: "The request for the sleeping one waits while the other finishes its running requests and is put to sleep. If you set priorities, the higher one goes first.",
  },
  {
    q: "What happens if nobody is using a model?",
    a: "Each model sleeps after its own idle time, whatever its priority. With no traffic, every model ends up asleep.",
  },
  {
    q: "Are my prompts stored?",
    a: "No. The router records which model was called, the status, how long it took, how long it waited and the token counts. Prompts and answers are never written down.",
  },
  {
    q: "Do the model containers need an API key?",
    a: "Only if you start them with one. A container bound to 127.0.0.1 can go without. If you do give a model a key, Wakeful stores it in its database so it can call the container; it is never shown again, logged or put in the audit trail.",
  },
] as const;

export const PRIORITY_STEPS = [
  { who: "Summarizer", note: "priority 0", state: "awake", text: "is answering a request" },
  { who: "Support bot", note: "priority 5", state: "waiting", text: "asks for the same GPU" },
  { who: "Summarizer", note: "priority 0", state: "sleeping", text: "finishes, takes no new requests, steps aside" },
  { who: "Support bot", note: "priority 5", state: "awake", text: "wakes and answers" },
] as const;
