"use client";

import { useSyncExternalStore } from "react";

const calendar = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/Los_Angeles",
  year: "numeric",
});
const currentYear = () => calendar.format(Date.now());

function subscribe(refresh: () => void) {
  let timer: number;
  function sync() {
    // Pacific midnight always falls on an hour boundary. Realign after sleep or clock changes.
    const hour = 3_600_000;
    window.clearTimeout(timer);
    timer = window.setTimeout(sync, hour - (Date.now() % hour));
    refresh();
  }

  sync();
  window.addEventListener("pageshow", sync);
  document.addEventListener("visibilitychange", sync);
  return () => {
    window.clearTimeout(timer);
    window.removeEventListener("pageshow", sync);
    document.removeEventListener("visibilitychange", sync);
  };
}

export function FooterYear() {
  // Replace even a cached server year once the live clock is connected.
  const year = useSyncExternalStore(subscribe, currentYear, () => null);
  return year ?? <span suppressHydrationWarning>{currentYear()}</span>;
}
