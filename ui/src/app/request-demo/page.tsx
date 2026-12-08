"use client";

import { useState } from "react";

import { BrandLogo } from "@/components/BrandLogo";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { hqRequest, useHqBackendUrl } from "@/lib/hq/client";

export default function RequestDemoPage() {
  const baseUrl = useHqBackendUrl();
  const [form, setForm] = useState({ name: "", email: "", company: "", phone: "", message: "", website: "" });
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setState("busy");
    setError(null);
    try {
      await hqRequest(baseUrl, "/public/demo-requests", {
        method: "POST",
        auth: false,
        body: {
          name: form.name,
          email: form.email,
          company: form.company || null,
          phone: form.phone || null,
          message: form.message || null,
          website: form.website || null,
        },
      });
      setState("done");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
      setState("idle");
    }
  }

  return (
    <div className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-6 px-4 py-10">
      <BrandLogo className="h-8" />
      <div>
        <h1 className="text-2xl font-semibold">Request a demo</h1>
        <p className="text-sm text-muted-foreground">24/7 AI Call Agent by Z Cloud Digitech. Tell us about your business and we will get back to you.</p>
      </div>
      {state === "done" ? (
        <p role="status">Thank you. We have received your request and will contact you shortly.</p>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-4">
          <div className="flex flex-col gap-2"><Label htmlFor="rd-name">Name</Label><Input id="rd-name" required minLength={2} value={form.name} onChange={set("name")} /></div>
          <div className="flex flex-col gap-2"><Label htmlFor="rd-email">Work email</Label><Input id="rd-email" type="email" required value={form.email} onChange={set("email")} /></div>
          <div className="flex flex-col gap-2"><Label htmlFor="rd-company">Company</Label><Input id="rd-company" value={form.company} onChange={set("company")} /></div>
          <div className="flex flex-col gap-2"><Label htmlFor="rd-phone">Phone</Label><Input id="rd-phone" type="tel" value={form.phone} onChange={set("phone")} /></div>
          <div className="flex flex-col gap-2"><Label htmlFor="rd-msg">What would you like to automate?</Label><Textarea id="rd-msg" maxLength={2000} value={form.message} onChange={set("message")} /></div>
          {/* Honeypot: hidden from people, bots fill it. */}
          <div aria-hidden="true" className="absolute left-[-9999px] h-0 w-0 overflow-hidden">
            <label>Website<input tabIndex={-1} autoComplete="off" value={form.website} onChange={set("website")} /></label>
          </div>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <Button type="submit" disabled={state === "busy"}>{state === "busy" ? "Sending…" : "Request demo"}</Button>
        </form>
      )}
    </div>
  );
}
