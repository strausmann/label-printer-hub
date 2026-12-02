// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { ReactNode } from "react";
import { useHubEvents } from "../api/events";
import { LiveStatus, useLiveDown } from "./LiveStatus";
import { PrintToasts } from "./PrintToasts";
import { RollToast } from "./RollToast";
import { PullToRefresh } from "./PullToRefresh";
import { SessionStatus } from "./SessionStatus";
import { Sidebar } from "./Sidebar";
import { TabBar } from "./TabBar";
import { TopBar } from "./TopBar";
import { UpdateToast } from "./UpdateNotice";

/** Sidebar on desktop, bottom tab bar on a phone (breakpoint 1024 px), search and Scan on top. */
export function AppShell({ children }: { children: ReactNode }) {
  const { t } = useLingui();
  const { connected, connecting, reconnect } = useHubEvents();
  const livePaused = useLiveDown(connected);
  return (
    <div className="flex min-h-dvh">
      <a
        href="#content"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById("content")?.focus();
        }}
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-r2 focus:bg-surface focus:px-4 focus:py-2 focus:font-bold"
      >
        {t`Skip to content`}
      </a>
      <Sidebar />
      {/* The sidebar is a fixed box (#341): the column beside it leaves its width free. */}
      <div className="flex min-w-0 flex-1 flex-col lg:pl-64">
        <TopBar livePaused={livePaused} />
        <main id="content" tabIndex={-1} className="flex-1 p-4 pb-32 outline-none lg:p-8 lg:pb-8">
          <SessionStatus />
          <LiveStatus connected={connected} connecting={connecting} onReconnect={reconnect} />
          <div className="mx-auto w-full max-w-[112rem]">{children}</div>
        </main>
      </div>
      <UpdateToast />
      <PrintToasts />
      <RollToast />
      <PullToRefresh />
      <TabBar />
    </div>
  );
}
