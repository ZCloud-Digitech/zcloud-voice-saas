import { NextResponse } from "next/server";

// Update checks against a third-party registry are disabled: Z Cloud Voice never phones home.
export async function GET() {
  return NextResponse.json({ latest: null }, { status: 200 });
}
