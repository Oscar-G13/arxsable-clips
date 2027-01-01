import { act, render } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { FooterYear } from "@/components/marketing/footer-year";

it("updates through Pacific New Years, including after a suspended page resumes", () => {
  vi.useFakeTimers();
  try {
    vi.setSystemTime(new Date("2027-01-01T07:59:59.999Z"));
    const { container, unmount } = render(<FooterYear />);
    expect(container.textContent).toBe("2026");
    act(() => { vi.advanceTimersByTime(1); });
    expect(container.textContent).toBe("2027");
    act(() => { vi.advanceTimersByTime(365 * 86_400_000); });
    expect(container.textContent).toBe("2028");
    act(() => { vi.advanceTimersByTime(366 * 86_400_000); });
    expect(container.textContent).toBe("2029");
    vi.setSystemTime(new Date("2035-01-02T22:00:00Z"));
    act(() => { window.dispatchEvent(new Event("pageshow")); });
    expect(container.textContent).toBe("2035");
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  } finally {
    vi.useRealTimers();
  }
});
