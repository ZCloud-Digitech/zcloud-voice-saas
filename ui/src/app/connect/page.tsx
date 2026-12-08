import { redirect } from "next/navigation";

// Account linking with a third-party cloud is not part of Z Cloud Voice.
export default function Page() {
  redirect("/provider-connections");
}
