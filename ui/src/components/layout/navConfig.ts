import {
  AudioLines,
  CircleDollarSign,
  Code2,
  Database,
  FileText,
  Home,
  type LucideIcon,
  Megaphone,
  Phone,
  Plug,
  ShieldCheck,
  TrendingUp,
  Unplug,
  Wallet,
  Workflow,
  Wrench,
} from "lucide-react";

export type SidebarNavItem = {
  title: string;
  url: string;
  icon: LucideIcon;
  showsTelephonyWarning?: boolean;
};

export type SidebarNavSection = {
  label?: string;
  items: SidebarNavItem[];
};

export const NAV_SECTIONS: SidebarNavSection[] = [
  {
    items: [
      {
        title: "Overview",
        url: "/overview",
        icon: Home,
      },
    ],
  },
  {
    label: "BUILD",
    items: [
      {
        title: "Voice Agents",
        url: "/workflow",
        icon: Workflow,
      },
      {
        title: "Providers",
        url: "/provider-connections",
        icon: Plug,
      },
      {
        title: "Telephony",
        url: "/telephony-configurations",
        icon: Phone,
        showsTelephonyWarning: true,
      },
      {
        title: "Tools",
        url: "/tools",
        icon: Wrench,
      },
      {
        title: "Credentials",
        url: "/credentials",
        icon: ShieldCheck,
      },
      {
        title: "Files",
        url: "/files",
        icon: Database,
      },
      {
        title: "Campaigns",
        url: "/campaigns",
        icon: Megaphone,
      },
      {
        title: "Recordings",
        url: "/recordings",
        icon: AudioLines,
      },
      {
        title: "Call Setup",
        url: "/settings/telephony",
        icon: Phone,
      },
      {
        title: "Integrations",
        url: "/integrations",
        icon: Unplug,
      },
      {
        title: "Developers",
        url: "/developers",
        icon: Code2,
      },
    ],
  },
  {
    label: "MANAGE",
    items: [
      {
        title: "Agent Runs",
        url: "/usage",
        icon: TrendingUp,
      },
      {
        title: "Plan & Payment",
        url: "/plan",
        icon: Wallet,
      },
      {
        title: "Billing",
        url: "/billing",
        icon: CircleDollarSign,
      },
      {
        title: "Reports",
        url: "/reports",
        icon: FileText,
      }
    ],
  },
];
