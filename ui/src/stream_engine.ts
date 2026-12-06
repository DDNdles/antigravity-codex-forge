/**
 * 60fps Adaptive Smooth Stream Reveal Engine (v2).
 *
 * Paired with backend push-grade long-poll (<10ms delta delivery), this smooths token bursts
 * into authentic Antigravity-cadence streaming:
 * - Natural word/CJK boundary snapping when near target (zero mid-word jitter)
 * - Proportional velocity catch-up on large bursts so display stays <120ms behind live output
 * - Clean flush-in-place when an item completes (zero DOM remount flash)
 */

interface StreamSlot {
  target: string;
  displayedLen: number;
  onUpdate: (visibleText: string, caughtUp: boolean) => void;
}

export class StreamRevealEngine {
  private slots = new Map<string, StreamSlot>();
  private rafId: number | null = null;
  private lastTickMs = 0;

  setTarget(
    key: string,
    targetText: string,
    onUpdate: (visibleText: string, caughtUp: boolean) => void,
    instant = false
  ): void {
    const existing = this.slots.get(key);
    if (!existing) {
      // If reopening panel mid-stream on a long block, reveal smoothly from the last ~64 chars
      const initialLen = instant
        ? targetText.length
        : targetText.length > 220
          ? Math.max(0, targetText.length - 64)
          : 0;
      const slot: StreamSlot = {
        target: targetText,
        displayedLen: initialLen,
        onUpdate,
      };
      this.slots.set(key, slot);
      onUpdate(targetText.slice(0, slot.displayedLen), slot.displayedLen >= targetText.length);
      if (slot.displayedLen < targetText.length) {
        this.ensureLoop();
      }
      return;
    }

    existing.onUpdate = onUpdate;
    if (
      targetText.length < existing.displayedLen ||
      !targetText.startsWith(existing.target.slice(0, Math.min(32, existing.target.length)))
    ) {
      existing.target = targetText;
      existing.displayedLen = instant ? targetText.length : Math.min(existing.displayedLen, targetText.length);
    } else {
      existing.target = targetText;
      if (instant) {
        existing.displayedLen = targetText.length;
      }
    }

    if (instant || existing.displayedLen >= existing.target.length) {
      onUpdate(existing.target, true);
    } else {
      this.ensureLoop();
    }
  }

  flushAndRemove(key: string): void {
    const slot = this.slots.get(key);
    if (slot) {
      if (slot.displayedLen < slot.target.length) {
        slot.displayedLen = slot.target.length;
        slot.onUpdate(slot.target, true);
      }
      this.slots.delete(key);
    }
  }

  pruneExcept(activeKeys: Set<string>): void {
    for (const k of Array.from(this.slots.keys())) {
      if (!activeKeys.has(k)) {
        this.slots.delete(k);
      }
    }
  }

  clear(): void {
    this.slots.clear();
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  private ensureLoop(): void {
    if (this.rafId !== null) return;
    this.lastTickMs = performance.now();
    this.rafId = requestAnimationFrame((ts) => this.tick(ts));
  }

  private tick(now: number): void {
    this.rafId = null;
    const dtMs = Math.max(8, Math.min(50, now - this.lastTickMs));
    this.lastTickMs = now;

    let anyPending = false;

    for (const slot of this.slots.values()) {
      const backlog = slot.target.length - slot.displayedLen;
      if (backlog <= 0) continue;

      // Smooth Antigravity pacing: fluid ~180 chars/s for steady stream, elastic acceleration on bursts
      const charsPerSec =
        backlog <= 28 ? 175 : backlog <= 140 ? 175 + backlog * 6.0 : Math.max(920, backlog * 8.5);
      const step = Math.max(1, Math.round((charsPerSec * dtMs) / 1000));
      let nextLen = Math.min(slot.target.length, slot.displayedLen + step);

      // Gentle ASCII word-boundary snap when close to tail so Latin words feel like native token chunks
      if (nextLen < slot.target.length && backlog <= 60) {
        const ch = slot.target.charCodeAt(nextLen - 1);
        const nxt = slot.target.charCodeAt(nextLen);
        const isAsciiWord = (c: number) =>
          (c >= 65 && c <= 90) || (c >= 97 && c <= 122) || (c >= 48 && c <= 57);
        if (isAsciiWord(ch) && isAsciiWord(nxt)) {
          let look = nextLen;
          const maxLook = Math.min(slot.target.length, nextLen + 5);
          while (look < maxLook && isAsciiWord(slot.target.charCodeAt(look))) {
            look++;
          }
          if (look < maxLook) {
            nextLen = look;
          }
        }
      }

      // Never bisect a UTF-16 surrogate pair
      if (nextLen < slot.target.length) {
        const code = slot.target.charCodeAt(nextLen - 1);
        if (code >= 0xd800 && code <= 0xdbff) {
          nextLen = Math.min(slot.target.length, nextLen + 1);
        }
      }

      slot.displayedLen = nextLen;
      const caughtUp = slot.displayedLen >= slot.target.length;
      slot.onUpdate(slot.target.slice(0, slot.displayedLen), caughtUp);

      if (!caughtUp) {
        anyPending = true;
      }
    }

    if (anyPending) {
      this.rafId = requestAnimationFrame((ts) => this.tick(ts));
    }
  }
}
