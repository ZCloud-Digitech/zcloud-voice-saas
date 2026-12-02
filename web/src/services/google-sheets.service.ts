import { db } from '@/lib/db';
import { describeHttpError, getGoogleAccessToken, getIntegration } from '@/services/integration-credentials.service';

export interface SheetAppointmentPayload {
  bookingId: string;
  customerName: string;
  phone: string;
  email?: string | null;
  serviceName: string;
  date: string;
  time: string;
  timezone?: string;
  tenantId: string;
  agentId?: string | null;
  status: string;
  createdAt: string;
}

export interface SheetSyncResult {
  /** true only when Google confirmed the row was appended. */
  success: boolean;
  sheetSyncStatus: 'SUCCESS' | 'FAILED' | 'SKIPPED';
  /** Real row reference reported by Google (e.g. "Appointments!A7:L7"). */
  sheetRowId?: string;
  error?: string;
}

/**
 * Google Sheets Integration Service.
 * SUCCESS only when the Sheets API confirms the append (and returns the updated range).
 * SKIPPED when the tenant has no connected Sheets integration; FAILED with the provider error otherwise.
 * The database appointment is never affected.
 */
export class GoogleSheetsService {
  async syncAppointment(payload: SheetAppointmentPayload): Promise<SheetSyncResult> {
    try {
      const existing = await db.appointment.findUnique({
        where: { id: payload.bookingId },
        select: { sheetSyncStatus: true, sheetRowId: true },
      });
      if (existing?.sheetSyncStatus === 'SUCCESS' && existing?.sheetRowId) {
        return { success: true, sheetSyncStatus: 'SUCCESS', sheetRowId: existing.sheetRowId };
      }

      const integration = await getIntegration(payload.tenantId, 'GOOGLE_SHEETS');
      if (!integration) {
        return {
          success: false,
          sheetSyncStatus: 'SKIPPED',
          error: 'Google Sheets integration is not connected for this tenant; nothing was written.',
        };
      }
      const { spreadsheetId } = integration.settings;
      const sheetName: string = integration.settings.sheetName || 'Appointments';
      if (!spreadsheetId) {
        return { success: false, sheetSyncStatus: 'SKIPPED', error: 'Google Sheets integration has no spreadsheetId.' };
      }

      const accessToken = await getGoogleAccessToken(integration.settings);
      // Booking ID, Customer, Phone, Email, Service, Date, Time, Timezone, Agent, Created At, Status
      const row = [
        payload.bookingId,
        payload.customerName,
        payload.phone,
        payload.email || '',
        payload.serviceName,
        payload.date,
        payload.time,
        payload.timezone || '',
        payload.agentId || '',
        payload.createdAt,
        payload.status,
      ];
      const url =
        `https://sheets.googleapis.com/v4/spreadsheets/${encodeURIComponent(spreadsheetId)}` +
        `/values/${encodeURIComponent(sheetName)}:append?valueInputOption=USER_ENTERED&insertDataOption=INSERT_ROWS`;
      const res = await fetch(url, {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ values: [row] }),
        signal: AbortSignal.timeout(10000),
      });
      if (!res.ok) {
        return { success: false, sheetSyncStatus: 'FAILED', error: `Google Sheets API ${await describeHttpError(res)}` };
      }
      const json: any = await res.json().catch(() => ({}));
      const updatedRange: string | undefined = json?.updates?.updatedRange;
      if (!updatedRange) {
        return { success: false, sheetSyncStatus: 'FAILED', error: 'Google Sheets did not confirm an updated range.' };
      }
      return { success: true, sheetSyncStatus: 'SUCCESS', sheetRowId: updatedRange };
    } catch (err: any) {
      return { success: false, sheetSyncStatus: 'FAILED', error: err.message || 'Google Sheets sync failed' };
    }
  }
}

export const googleSheetsService = new GoogleSheetsService();
