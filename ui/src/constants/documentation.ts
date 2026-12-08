// External product documentation is OPT-IN. Set NEXT_PUBLIC_DOCS_URL (e.g. your own docs site)
// to enable "Learn more" links; when it is unset every URL below is "" and <DocLink> renders
// nothing, so no link ever points outside Z Cloud Voice.
export const DOCS_BASE = (process.env.NEXT_PUBLIC_DOCS_URL || "").replace(/\/+$/, "");

export const SUPPORT_EMAIL = process.env.NEXT_PUBLIC_SUPPORT_EMAIL || "zclouddigitech@gmail.com";

export const docsUrl = (path: string): string => (DOCS_BASE ? `${DOCS_BASE}${path}` : "");

export const NODE_DOCUMENTATION_URLS: Record<string, string> = {
    startCall: docsUrl("/voice-agent/start-call"),
    endCall: docsUrl("/voice-agent/end-call"),
    agent: docsUrl("/voice-agent/agent"),
    global: docsUrl("/voice-agent/global"),
    apiTrigger: docsUrl("/voice-agent/api-trigger"),
    webhook: docsUrl("/voice-agent/webhook"),
    qaAnalysis: docsUrl("/getting-started"),
};

export const CONTEXT_VARIABLES_DOC_URL = docsUrl("/core-concepts/context-and-variables");

export const TOOLS_INTRODUCTION_DOC_URL = docsUrl("/voice-agent/tools/introduction");

export const KNOWLEDGE_BASE_DOC_URL = docsUrl("/voice-agent/knowledge-base");

export const PRE_CALL_DATA_FETCH_DOC_URL = docsUrl("/voice-agent/pre-call-data-fetch");

export const SETTINGS_DOCUMENTATION_URLS: Record<string, string> = {
    general: docsUrl("/voice-agent/editing-a-workflow"),
    modelOverrides: docsUrl("/configurations/inference-providers"),
    templateVariables: docsUrl("/voice-agent/template-variables"),

    recordings: docsUrl("/voice-agent/pre-recorded-audio"),
    deployment: docsUrl("/voice-agent/add-to-website"),
};

export const WIDGET_CONTEXT_DOC_URL = docsUrl("/voice-agent/add-to-website#pass-context-to-the-agent");

export const WIDGET_MODE_DOCUMENTATION_URLS: Record<"floating" | "inline" | "headless", string> = {
    floating: docsUrl("/voice-agent/add-to-website#floating-widget"),
    inline: docsUrl("/voice-agent/add-to-website#inline-component"),
    headless: docsUrl("/voice-agent/add-to-website#headless-mode"),
};

export const TOOL_DOCUMENTATION_URLS: Record<string, string> = {
    http_api: docsUrl("/voice-agent/tools/http-api"),
    end_call: docsUrl("/voice-agent/tools/end-call"),
    transfer_call: docsUrl("/voice-agent/tools/call-transfer"),
};
