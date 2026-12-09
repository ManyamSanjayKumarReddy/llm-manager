import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";

import { setCsrfToken } from "../src/api/client";
import { App } from "../src/App";
import { NEEDS } from "../src/features/landing/content";
import { mockApi, overview, page, status, visit } from "./helpers";

const notLoggedIn = () => ({ status: 401, body: { detail: "not logged in" } });
const admin = { username: "root", role: "admin", csrf_token: "c" };
const signedIn = {
  "GET /api/auth/me": () => ({ body: admin }),
  "GET /api/status": () => ({ body: status }),
  "GET /api/overview": () => ({ body: overview() }),
  "GET /api/events": (_: RequestInit, q: URLSearchParams) => ({ body: page([], q) }),
};

let scrollSpy: MockInstance<typeof window.scrollTo>;

beforeEach(() => {
  visit("/");
  vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} unobserve() {} takeRecords() { return []; } });
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }));
  scrollSpy = vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); setCsrfToken(""); });

const HERO = /Run more models on the GPUs you already own/;

describe("landing page", () => {
  const open = async () => {
    mockApi({ "GET /api/auth/me": notLoggedIn });
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("heading", { level: 1, name: HERO });
    return user;
  };

  it("is what a signed-out visitor sees first", async () => {
    await open();
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main");
  });

  it("explains the product in sections people can jump to", async () => {
    await open();
    for (const heading of [/run models as a shared service/, /Fits inside your network/, /From a bare GPU server/, /where your data lives/, /No new SDK/, /Ask your GPU fleet/, /GPUs they control/, /Requirements and current limitations/, /Common questions/, /on your own GPUs/]) {
      expect(screen.getByRole("heading", { level: 2, name: heading })).toBeInTheDocument();
    }
    const nav = screen.getByRole("navigation", { name: "Page sections" });
    const targets = [["Platform", "#platform"], ["Architecture", "#architecture"], ["Deployment", "#deployment"], ["Security", "#security"], ["Developers", "#developers"], ["MCP", "#mcp"], ["FAQ", "#faq"]] as const;
    for (const [label, target] of targets) {
      expect(within(nav).getByRole("link", { name: label })).toHaveAttribute("href", target);
      expect(document.querySelector(target)).not.toBeNull(); // the link points at a real section
    }
    for (const link of screen.getAllByRole("link").filter((a) => a.getAttribute("href")?.startsWith("#"))) {
      expect(document.querySelector(link.getAttribute("href") as string)).not.toBeNull(); // no dead anchors anywhere
    }
  });

  it("says what is an illustration and how the figures were measured", async () => {
    await open();
    expect(screen.getByText("Illustrative data")).toBeInTheDocument();
    expect(screen.getByText(/Measured in our cloud test/)).toBeInTheDocument();
    expect(screen.getByText("Example", { selector: "figcaption" })).toBeInTheDocument();
  });

  it("switches platform areas with the mouse and the arrow keys", async () => {
    const user = await open();
    const tabs = screen.getByRole("tablist", { name: "Platform areas" });
    expect(within(tabs).getByRole("tab", { name: "Scheduling" })).toHaveAttribute("aria-selected", "true");
    await user.click(within(tabs).getByRole("tab", { name: "Server operations" }));
    expect(screen.getByRole("heading", { name: "Run your GPU servers from one console" })).toBeInTheDocument();
    await user.keyboard("{ArrowRight}");
    const next = within(tabs).getByRole("tab", { name: "Access and usage" });
    expect(next).toHaveAttribute("aria-selected", "true");
    expect(next).toHaveFocus();
    await user.keyboard("{End}{ArrowRight}"); // past the last one comes the first
    expect(within(tabs).getByRole("tab", { name: "Scheduling" })).toHaveAttribute("aria-selected", "true");
  });

  it("has a menu for narrow screens that closes again", async () => {
    const user = await open();
    const menu = screen.getByRole("button", { name: "Menu" });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    await user.click(menu);
    expect(menu).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(menu).toHaveAttribute("aria-expanded", "false");
    await user.click(menu);
    await user.click(within(screen.getByRole("navigation", { name: "Page sections" })).getByRole("link", { name: "Security" }));
    expect(menu).toHaveAttribute("aria-expanded", "false");
  });

  it("lists the same requirements as the server check, and says what is not available", async () => {
    const headings = readFileSync(resolve(process.cwd(), "../docs/REQUIREMENTS.md"), "utf8")
      .split("\n").filter((line) => line.startsWith("## ")).map((line) => line.slice(3));
    expect(NEEDS.map((n) => n.title)).toEqual(headings);
    await open();
    expect(screen.getByRole("heading", { name: "Not available today" })).toBeInTheDocument();
    expect(screen.getByText(/Single sign-on/)).toBeInTheDocument();
  });

  it("presents the MCP server as read-only, with the command to connect it", async () => {
    await open();
    expect(screen.getByLabelText("Assistant setup")).toHaveTextContent("claude mcp add --transport http wakeful");
    expect(screen.getByLabelText("Assistant setup")).toHaveTextContent(`${window.location.origin}/api/mcp`);
    expect(screen.getByText(/nothing can be started, stopped or changed/)).toBeInTheDocument();
    expect(screen.getByText("Example conversation")).toBeInTheDocument(); // not a real transcript
    expect(screen.getByText(/sent to the model behind it/)).toBeInTheDocument();
    expect(screen.getByText(/MCP only reads/)).toBeInTheDocument(); // also listed as not available
  });

  it("offers a pilot by email", async () => {
    await open();
    expect(screen.getByRole("link", { name: "Email us about a pilot" })).toHaveAttribute("href", "mailto:sanjaykumarreddymanyam@gmail.com?subject=Wakeful%20design%20partner");
    expect(screen.getAllByRole("link", { name: "Request a pilot" })[0]).toHaveAttribute("href", "#pilot");
  });

  it("answers the common questions", async () => {
    const user = await open();
    await user.click(screen.getByText("Does it create or download models?"));
    expect(screen.getByText(/The agent only manages containers it created/)).toBeVisible();
    expect(screen.getByText("Do I have to open a port on my GPU server?")).toBeInTheDocument();
  });

  it("shows the install command and code samples with the page's own address", async () => {
    const user = await open();
    expect(screen.getByLabelText("Install command")).toHaveTextContent(`curl -fsSL ${window.location.origin}/install-agent.sh | sudo bash -s -- wkt_`);
    expect(screen.getByLabelText("Example request")).toHaveTextContent(`${window.location.origin}/v1/chat/completions`);
    await user.click(screen.getByRole("tab", { name: "Python" }));
    expect(screen.getByLabelText("Example request")).toHaveTextContent("OpenAI(base_url=");
    await user.click(screen.getByRole("tab", { name: "Node.js" }));
    expect(screen.getByLabelText("Example request")).toHaveTextContent("new OpenAI({ baseURL:");
  });

  it("does not show the landing page's call to action to someone who is signed in", async () => {
    visit("/overview");
    mockApi(signedIn);
    render(<App />);
    expect(await screen.findByRole("navigation", { name: "Sections" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: HERO })).not.toBeInTheDocument();
  });
});

describe("signing in from the landing page", () => {
  it("leads to /signin and back", async () => {
    mockApi({ "GET /api/auth/me": notLoggedIn });
    const user = userEvent.setup();
    render(<App />);
    const links = await screen.findAllByRole("link", { name: "Sign in" });
    expect(links.length).toBeGreaterThan(1);
    for (const link of links) expect(link).toHaveAttribute("href", "/signin");

    await user.click(links[0] as HTMLElement);
    expect(await screen.findByLabelText("Password")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/signin");

    await user.click(screen.getByRole("link", { name: "Back to home" }));
    expect(await screen.findByRole("heading", { level: 1, name: HERO })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/");
  });
});

describe("logo and in-page links", () => {
  it("takes a signed-in person to the landing page, which offers the dashboard", async () => {
    visit("/models");
    mockApi({ ...signedIn, "GET /api/models": (_: RequestInit, q: URLSearchParams) => ({ body: page([], q) }) });
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("heading", { level: 1, name: "Models" });
    const logo = screen.getByRole("link", { name: "Wakeful home" });
    expect(logo).toHaveAttribute("href", "/");
    await user.click(logo);

    expect(await screen.findByRole("heading", { level: 1, name: HERO })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
    const open = screen.getAllByRole("link", { name: "Open dashboard" });
    expect(open.length).toBeGreaterThan(1);
    for (const link of open) expect(link).toHaveAttribute("href", "/overview");

    await user.click(open[0] as HTMLElement);
    expect(await screen.findByRole("navigation", { name: "Sections" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/overview");
  });

  it("the logo leads home from the sign-in page too", async () => {
    visit("/signin");
    mockApi({ "GET /api/auth/me": notLoggedIn });
    const user = userEvent.setup();
    render(<App />);
    await screen.findByLabelText("Password");
    expect(screen.getByRole("link", { name: "Wakeful home" })).toHaveAttribute("href", "/");
    await user.click(screen.getByRole("link", { name: "Wakeful home" }));
    expect(await screen.findByRole("heading", { level: 1, name: HERO })).toBeInTheDocument();
  });

  it("jumping to a section does not throw you back to the top, but changing page does", async () => {
    mockApi({ "GET /api/auth/me": notLoggedIn });
    const scrollTo = scrollSpy;
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("heading", { level: 1, name: HERO });
    scrollTo.mockClear();
    await user.click(within(screen.getByRole("navigation", { name: "Page sections" })).getByRole("link", { name: "FAQ" }));
    expect(scrollTo).not.toHaveBeenCalled();
    await user.click(screen.getAllByRole("link", { name: "Sign in" })[0] as HTMLElement);
    expect(scrollTo).toHaveBeenCalledWith({ top: 0 });
  });
});

describe("pinned page title", () => {
  const routes = {
    ...signedIn,
    "GET /api/overview": () => ({ body: overview() }),
  };

  /** Pretend the page is scrolled: the big title sits at ``headBottom``, the navigation ends at 64. */
  function scrollTo(headBottom: number) {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const bottom = this.classList.contains("shell-bar") ? 64 : this.classList.contains("page-head") ? headBottom : 0;
      return { bottom, top: bottom - 50, left: 0, right: 0, width: 0, height: 50, x: 0, y: 0, toJSON() { return {}; } };
    });
    window.dispatchEvent(new Event("scroll"));
  }

  it("stays out of the way at the top, and pins a slim copy once the big title has scrolled off", async () => {
    mockApi(routes);
    visit("/history");
    scrollTo(300); // title fully visible
    render(<App />);
    await screen.findByRole("heading", { level: 1, name: "History" });
    const pin = document.querySelector(".page-pin") as HTMLElement;
    expect(pin).not.toBeNull();
    await vi.waitFor(() => { expect(pin).not.toHaveClass("on"); });

    scrollTo(-120); // scrolled far past it
    await vi.waitFor(() => { expect(pin).toHaveClass("on"); });
    expect(within(pin).getByText("History")).toBeInTheDocument();
    expect(within(pin).getByText(/Every wake, sleep, swap and failure/)).toBeInTheDocument();

    scrollTo(300); // back to the top
    await vi.waitFor(() => { expect(pin).not.toHaveClass("on"); });
  });

  it("is a decoration: hidden from assistive technology so the title is not read twice", async () => {
    mockApi(routes);
    visit("/overview");
    render(<App />);
    await screen.findByRole("heading", { level: 1, name: "Overview" });
    expect(document.querySelector(".page-pin")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });
});

describe("limits page", () => {
  it("is public, says what Wakeful does not do, and leads back to the front page", async () => {
    visit("/limits");
    mockApi({ "GET /api/auth/me": notLoggedIn });
    render(<App />);
    await screen.findByRole("heading", { level: 1, name: /What Wakeful does not do/ });
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument(); // no sign-in needed
    for (const heading of [/What it works with/, /Capacity/, /What is measured, and what is not/, /Running Wakeful itself/, /Missing features/]) {
      expect(screen.getByRole("heading", { level: 2, name: heading })).toBeInTheDocument();
    }
    expect(screen.getByText("vLLM and NVIDIA GPUs only")).toBeInTheDocument();
    expect(screen.getByText("Single sign-on (SAML or OIDC)")).toBeInTheDocument(); // the list the landing page shares
    const nav = screen.getByRole("navigation", { name: "Page sections" });
    expect(within(nav).getByRole("link", { name: "Platform" })).toHaveAttribute("href", "/#platform");
    expect(document.querySelector('meta[name="robots"]')).toHaveAttribute("content", "index, follow");
  });

  it("is linked from the front page", async () => {
    visit("/");
    mockApi({ "GET /api/auth/me": notLoggedIn });
    render(<App />);
    await screen.findByRole("heading", { level: 1, name: HERO });
    expect(screen.getAllByRole("link", { name: /Limits|All the limits/ }).every((a) => a.getAttribute("href") === "/limits")).toBe(true);
  });
});
