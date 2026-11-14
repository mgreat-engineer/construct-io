import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams, Link } from "react-router-dom";
import { useApi } from "@/lib/api";
import { useMe } from "@/lib/me";

export default function PaymentResult() {
  const { result } = useParams();
  const [q] = useSearchParams();
  const api = useApi();
  const { reload } = useMe();
  const nav = useNavigate();
  const [state, setState] = useState(result === "success" ? "checking" : "cancelled");

  useEffect(() => {
    if (result !== "success") return;
    let n = 0, stop = false;
    const poll = async () => {
      try {
        const { data } = await api.get(`/payments/status/${q.get("session_id")}`);
        if (data.payment_status === "paid") {
          await api.post("/billing/sync");
          await reload();
          setState("paid");
          setTimeout(() => nav("/onboarding"), 1200);
          return;
        }
      } catch {}
      if (++n < 15 && !stop) setTimeout(poll, 2000); else setState("pending");
    };
    poll();
    return () => { stop = true; };
  }, []); // eslint-disable-line

  return (
    <div className="min-h-screen grid place-items-center p-6">
      <div className="text-center max-w-sm" data-testid="payment-result">
        {state === "checking" && <p className="text-muted-foreground">Confirming your payment…</p>}
        {state === "paid" && <p className="text-lg font-medium" data-testid="payment-success-text">You're all set.</p>}
        {state === "pending" && <p className="text-muted-foreground">Payment still processing. Refresh in a minute.</p>}
        {state === "cancelled" && (
          <>
            <p className="text-lg font-medium">Checkout cancelled</p>
            <Link to="/onboarding" className="inline-block mt-4 text-primary text-sm" data-testid="payment-back-link">Back to plans</Link>
          </>
        )}
      </div>
    </div>
  );
}
