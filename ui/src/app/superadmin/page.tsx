import { redirect } from "next/navigation";

// Z Cloud Voice HQ portal.
export default function SuperadminRedirect() {
  redirect("/hq-admin");
}
