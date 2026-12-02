import React from "react";
import { ArrowRight, BookOpen, Brain, ShieldCheck, Workflow } from "lucide-react";
import { BrandLockup } from "./BrandLockup";
import { Button, Card, CardTitle } from "./ui";

export interface LandingPageProps {
  onOpenDashboard?: () => void;
  onRequestDemo?: () => void;
  docsHref?: string;
}

const CAPABILITIES = [
  {
    icon: Workflow,
    title: "Multi-Agent Runtime",
    description:
      "Durable task execution with checkpoints, heartbeat recovery, and persisted event bus.",
  },
  {
    icon: Brain,
    title: "Second Brain 2.0",
    description:
      "Hybrid search across your local knowledge base and Obsidian vault with pluggable embeddings.",
  },
  {
    icon: ShieldCheck,
    title: "Unified Security Gateway",
    description:
      "L0-L5 permission tiers, explicit approval center, and full audit trail for external actions.",
  },
];

const EDITIONS = [
  { name: "Community", note: "Self-hosted core, local models, Second Brain, security & data export." },
  { name: "Personal", note: "Extended voice and personal productivity integrations." },
  { name: "Professional", note: "Advanced workflows, custom skills, and priority runtime." },
  { name: "Business", note: "Team collaboration, shared knowledge, and budget controls." },
  { name: "Enterprise", note: "SSO, dedicated deployment, and custom governance policies." },
];

export function LandingPage({
  onOpenDashboard,
  onRequestDemo,
  docsHref = "#documentation",
}: LandingPageProps) {
  return (
    <div className="min-h-screen bg-j-background text-j-text">
      <header className="border-b border-j-border bg-j-surface/80 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
          <BrandLockup height={32} />
          <div className="flex items-center gap-3">
            <a
              href={docsHref}
              className="text-sm font-medium text-j-secondary hover:text-j-text transition-colors"
            >
              Documentation
            </a>
            {onOpenDashboard && (
              <Button variant="secondary" size="sm" onClick={onOpenDashboard}>
                Open Dashboard
              </Button>
            )}
            {onRequestDemo && (
              <Button variant="primary" size="sm" onClick={onRequestDemo}>
                Request Demo
              </Button>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-16 space-y-20">
        {/* Hero */}
        <section className="max-w-3xl space-y-6">
          <p className="text-xs font-mono uppercase tracking-widest text-j-accent">
            Private Intelligence Operating System
          </p>
          <h1 className="text-4xl sm:text-5xl font-bold tracking-tight text-j-text">
            Your intelligence. Your infrastructure. Your rules.
          </h1>
          <p className="text-base sm:text-lg text-j-secondary leading-relaxed">
            Self-hosted agentic operating system for orchestrating AI workflows, local and cloud
            models, and your Second Brain under explicit security controls.
          </p>
          <div className="flex flex-wrap items-center gap-3 pt-2">
            {onRequestDemo && (
              <Button variant="primary" size="lg" onClick={onRequestDemo}>
                <span>Request Demo</span>
                <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </Button>
            )}
            <a
              href={docsHref}
              className="inline-flex items-center gap-2 min-h-[44px] px-5 rounded-[var(--j-radius-md)] border border-j-border bg-j-elevated text-sm font-medium text-j-text hover:bg-j-card"
            >
              <BookOpen className="w-4 h-4" aria-hidden="true" />
              <span>Documentation</span>
            </a>
          </div>
        </section>

        {/* Capabilities */}
        <section className="space-y-6">
          <h2 className="text-2xl font-semibold text-j-text">Core Capabilities</h2>
          <div className="grid gap-4 md:grid-cols-3">
            {CAPABILITIES.map((cap) => {
              const Icon = cap.icon;
              return (
                <Card key={cap.title} className="space-y-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-[var(--j-radius-md)] bg-j-brand/15 text-j-accent">
                    <Icon className="w-5 h-5" aria-hidden="true" />
                  </div>
                  <CardTitle>{cap.title}</CardTitle>
                  <p className="text-sm text-j-secondary leading-relaxed">{cap.description}</p>
                </Card>
              );
            })}
          </div>
        </section>

        {/* Architecture & Privacy */}
        <section className="rounded-[var(--j-radius-xl)] border border-j-border bg-j-surface p-8 space-y-4">
          <h2 className="text-2xl font-semibold text-j-text">Architecture &amp; Privacy</h2>
          <p className="text-sm text-j-secondary leading-relaxed max-w-3xl">
            Jarvis OS runs on your own infrastructure (Docker / local host) with SQLite-backed
            state, audit logs, and data export always enabled. When you connect external cloud
            providers (such as Gemini, OpenAI, or Composio), requests to those providers depend on
            their network availability and terms.
          </p>
        </section>

        {/* Editions */}
        <section className="space-y-6">
          <h2 className="text-2xl font-semibold text-j-text">Editions</h2>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {EDITIONS.map((ed) => (
              <Card key={ed.name} className="flex flex-col justify-between space-y-2">
                <CardTitle>{ed.name}</CardTitle>
                <p className="text-xs text-j-secondary leading-relaxed">{ed.note}</p>
              </Card>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}
