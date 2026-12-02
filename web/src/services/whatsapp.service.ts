import { db } from '@/lib/db';
import { describeHttpError, getIntegration } from '@/services/integration-credentials.service';

export interface WhatsAppConfirmationPayload {
  bookingId: string;
  customerName: string;
  phone: string;
  serviceName: string;
  date: string;
  time: string;
  clinicName: string;
  tenantId: string;
}

export interface WhatsAppResult {
  /** true only when WhatsApp accepted the message and returned a real message id. */
  success: boolean;
  whatsappStatus: 'SENT' | 'FAILED' | 'SKIPPED';
  whatsappMessageId?: string;
  messageText?: string;
  /** Why nothing was sent (SKIPPED) or what failed (FAILED). */
  error?: string;
}

const GRAPH_API_VERSION = 'v20.0';

/**
 * WhatsApp Notification Service (Meta WhatsApp Cloud API).
 *
 * Truthful by construction:
 * - SENT only with a real `wamid` returned by Meta.
 * - SKIPPED when the tenant has no connected WhatsApp integration (nothing was sent).
 * - FAILED with the provider error otherwise.
 * The appointment itself is never rolled back by a notification problem.
 */
export class WhatsAppService {
  async sendAppointmentConfirmation(payload: WhatsAppConfirmationPayload): Promise<WhatsAppResult> {
    try {
      // 1. Idempotent retry: already sent with a real id
      const existing = await db.appointment.findUnique({
        where: { id: payload.bookingId },
        select: { whatsappStatus: true, whatsappMessageId: true },
      });
      if (existing?.whatsappStatus === 'SENT' && existing?.whatsappMessageId) {
        return { success: true, whatsappStatus: 'SENT', whatsappMessageId: existing.whatsappMessageId };
      }

      // 2. Tenant credentials (never platform-wide, never another tenant's)
      const integration = await getIntegration(payload.tenantId, 'WHATSAPP');
      if (!integration) {
        return {
          success: false,
          whatsappStatus: 'SKIPPED',
          error: 'WhatsApp integration is not connected for this tenant; no message was sent.',
        };
      }
      const { accessToken, phoneNumberId, templateName, templateLanguage } = integration.settings;
      if (!accessToken || !phoneNumberId) {
        return {
          success: false,
          whatsappStatus: 'SKIPPED',
          error: 'WhatsApp integration is missing accessToken or phoneNumberId; no message was sent.',
        };
      }

      const to = (payload.phone || '').replace(/[^\d]/g, '');
      if (to.length < 8) {
        return { success: false, whatsappStatus: 'SKIPPED', error: 'Recipient phone number is not a valid number.' };
      }

      const clinicName = payload.clinicName || 'our clinic';
      const messageText = [
        `Hi ${payload.customerName},`,
        '',
        'Your appointment has been booked.',
        `Date: ${payload.date}`,
        `Time: ${payload.time}`,
        `Clinic: ${clinicName}`,
        `Service: ${payload.serviceName}`,
        '',
        `Thank you for choosing ${clinicName}.`,
      ].join('\n');

      // 3. Business-initiated messages outside the 24h window need an approved template.
      const body = templateName
        ? {
            messaging_product: 'whatsapp',
            to,
            type: 'template',
            template: {
              name: templateName,
              language: { code: templateLanguage || 'en' },
              components: [
                {
                  type: 'body',
                  parameters: [payload.customerName, payload.date, payload.time, clinicName, payload.serviceName].map(
                    (text) => ({ type: 'text', text })
                  ),
                },
              ],
            },
          }
        : { messaging_product: 'whatsapp', to, type: 'text', text: { body: messageText } };

      const res = await fetch(`https://graph.facebook.com/${GRAPH_API_VERSION}/${phoneNumberId}/messages`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(10000),
      });
      if (!res.ok) {
        return { success: false, whatsappStatus: 'FAILED', error: `WhatsApp API ${await describeHttpError(res)}` };
      }
      const json: any = await res.json().catch(() => ({}));
      const messageId: string | undefined = json?.messages?.[0]?.id;
      if (!messageId) {
        return { success: false, whatsappStatus: 'FAILED', error: 'WhatsApp API accepted the request but returned no message id.' };
      }
      return { success: true, whatsappStatus: 'SENT', whatsappMessageId: messageId, messageText };
    } catch (err: any) {
      return { success: false, whatsappStatus: 'FAILED', error: err.message || 'WhatsApp notification failed' };
    }
  }
}

export const whatsappService = new WhatsAppService();
