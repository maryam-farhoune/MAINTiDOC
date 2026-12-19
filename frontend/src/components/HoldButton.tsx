import { ShieldCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";

/** Approbation par appui maintenu (souris, tactile ou clavier Espace/Entrée) :
 *  un clic accidentel ne crée jamais de ticket. */
export function HoldButton({ onConfirm, disabled, label, duration = 1200 }: {
  onConfirm: () => void; disabled?: boolean; label: string; duration?: number;
}) {
  const [p, setP] = useState(0);
  const raf = useRef<number | null>(null);
  const start = useRef(0);
  const fired = useRef(false);

  const stop = () => {
    if (raf.current) cancelAnimationFrame(raf.current);
    raf.current = null;
    if (!fired.current) setP(0);
  };
  const tick = (t: number) => {
    const v = Math.min(1, (t - start.current) / duration);
    setP(v);
    if (v >= 1) {
      fired.current = true;
      raf.current = null;
      onConfirm();
      return;
    }
    raf.current = requestAnimationFrame(tick);
  };
  const begin = () => {
    if (disabled || raf.current || fired.current) return;
    start.current = performance.now();
    raf.current = requestAnimationFrame(tick);
  };
  useEffect(() => () => { if (raf.current) cancelAnimationFrame(raf.current); }, []);
  useEffect(() => { if (!disabled) { fired.current = false; setP(0); } }, [disabled]);

  return (
    <button type="button" className="hold" disabled={disabled}
            style={{ ["--p" as string]: p }}
            onPointerDown={begin} onPointerUp={stop} onPointerLeave={stop} onPointerCancel={stop}
            onKeyDown={(e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); begin(); } }}
            onKeyUp={(e) => { if (e.key === " " || e.key === "Enter") stop(); }}
            aria-describedby="hold-help">
      <span className="fill" aria-hidden />
      <span className="label"><ShieldCheck size={18} /> {p > 0 && p < 1 ? "Maintenez…" : label}</span>
      <span id="hold-help" className="sr-only">Maintenez le bouton enfoncé pour approuver.</span>
    </button>
  );
}
