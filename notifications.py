"""
Email & SMS Notification System
SA Home Affairs — Asylum Seeker Management System
"""
import smtplib
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from database import get_db
import config


# ------------------------------------------------------------------ #
# EMAIL
# ------------------------------------------------------------------ #

EMAIL_TEMPLATE = """
<!DOCTYPE html>
<html>
<head><style>
  body {{ font-family: Arial, sans-serif; background: #f5f5f5; margin: 0; padding: 20px; }}
  .card {{ background: white; border-radius: 10px; padding: 30px; max-width: 600px; margin: 0 auto; }}
  .header {{ background: #006B3F; color: white; padding: 20px; border-radius: 8px 8px 0 0; text-align: center; }}
  .header h1 {{ margin: 0; font-size: 18px; }}
  .flag {{ display: flex; gap: 4px; justify-content: center; margin-bottom: 10px; }}
  .flag span {{ display: inline-block; width: 20px; height: 8px; border-radius: 2px; }}
  .body {{ padding: 20px 0; color: #333; line-height: 1.7; }}
  .case-box {{ background: #f0f7f4; border-left: 4px solid #006B3F; padding: 15px; border-radius: 4px; margin: 15px 0; }}
  .status {{ display: inline-block; padding: 6px 16px; border-radius: 20px; font-weight: bold; font-size: 14px; }}
  .footer {{ border-top: 1px solid #eee; padding-top: 15px; font-size: 12px; color: #999; text-align: center; }}
</style></head>
<body>
<div class="card">
  <div class="header">
    <h1>Department of Home Affairs</h1>
    <p style="margin:5px 0 0;font-size:13px;opacity:0.85">Republic of South Africa — Asylum Division</p>
  </div>
  <div class="body">
    <p>Dear {applicant_name},</p>
    {body}
    <div class="case-box">
      <strong>Case Number:</strong> {case_number}<br>
      <strong>Current Status:</strong> {status}<br>
      <strong>Date:</strong> {date}
    </div>
    <p>If you have any questions, please visit your nearest Home Affairs office with this case number.</p>
    <p>Regards,<br><strong>Department of Home Affairs</strong><br>Asylum Division</p>
  </div>
  <div class="footer">
    This is an official communication from the Department of Home Affairs, Republic of South Africa.<br>
    Ref: Refugees Act 130 of 1998 | Case: {case_number}
  </div>
</div>
</body>
</html>
"""

STATUS_MESSAGES = {
    'Approved': (
        'Asylum Application Approved — {case_number}',
        '<p>We are pleased to inform you that your application for asylum has been <strong style="color:#006B3F">APPROVED</strong>.</p>'
        '<p>You will be contacted with further instructions regarding your refugee status documentation. '
        'Please keep your case number safe for all future correspondence.</p>'
    ),
    'Rejected': (
        'Asylum Application Decision — {case_number}',
        '<p>After careful review of your application, we regret to inform you that your asylum claim has been <strong style="color:#dc3545">REJECTED</strong>.</p>'
        '<p>You have the right to appeal this decision within <strong>30 days</strong>. '
        'Please contact your nearest Home Affairs office to initiate an appeal.</p>'
    ),
    'Pending Interview': (
        'Interview Scheduled — {case_number}',
        '<p>Your asylum application is progressing. You have been scheduled for an <strong>interview</strong> to further assess your claim.</p>'
        '<p>Please ensure you bring all original documents and any additional evidence supporting your claim to the interview.</p>'
    ),
    'Requires Investigation': (
        'Case Under Investigation — {case_number}',
        '<p>Your asylum application requires further investigation. Our officers are reviewing your case.</p>'
        '<p>Please do not leave your current address without notifying Home Affairs. You may be contacted for additional information.</p>'
    ),
}


def send_email(to_email, subject, html_body, text_body=None):
    """Send an email via SMTP. Returns (success, message)."""
    if not config.EMAIL_CONFIGURED:
        return False, "Email not configured. Add SMTP settings to .env file."
    if not to_email:
        return False, "No recipient email address."

    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From']    = f"{config.SMTP_FROM_NAME} <{config.SMTP_FROM}>"
        msg['To']      = to_email

        if text_body:
            msg.attach(MIMEText(text_body, 'plain'))
        msg.attach(MIMEText(html_body, 'html'))

        context = ssl.create_default_context()
        with smtplib.SMTP(config.SMTP_SERVER, config.SMTP_PORT) as server:
            server.ehlo()
            server.starttls(context=context)
            server.login(config.SMTP_EMAIL, config.SMTP_PASSWORD)
            server.sendmail(config.SMTP_FROM, to_email, msg.as_string())

        return True, "Email sent successfully."
    except Exception as e:
        return False, f"Email error: {str(e)}"


def send_status_notification(case_number, applicant_name, applicant_email, new_status):
    """Send a status change email to the applicant."""
    if not applicant_email:
        log_notification(case_number, 'email', applicant_email, f'Status: {new_status}', 'No email address on file', False, 'No email address')
        return False, "No email on file"

    subject_tpl, body_tpl = STATUS_MESSAGES.get(new_status, (
        f'Case Update — {{case_number}}',
        f'<p>Your case status has been updated to: <strong>{new_status}</strong></p>'
    ))

    subject = subject_tpl.format(case_number=case_number)
    html = EMAIL_TEMPLATE.format(
        applicant_name=applicant_name,
        body=body_tpl,
        case_number=case_number,
        status=new_status,
        date=datetime.now().strftime('%d %B %Y')
    )

    success, msg = send_email(applicant_email, subject, html)
    log_notification(case_number, 'email', applicant_email, subject, f'Status change: {new_status}', success, msg)
    return success, msg


def send_interview_notification(case_number, applicant_name, applicant_email, interview_date, interview_time, location):
    """Send interview appointment email."""
    if not applicant_email:
        return False, "No email on file"

    subject = f"Interview Appointment Scheduled — {case_number}"
    body = f"""
    <p>Your interview has been scheduled. Please note the details below:</p>
    <table style="width:100%;border-collapse:collapse;margin:15px 0">
      <tr><td style="padding:8px;background:#f8f9fa;font-weight:bold;width:40%">Date:</td><td style="padding:8px">{interview_date}</td></tr>
      <tr><td style="padding:8px;background:#f8f9fa;font-weight:bold">Time:</td><td style="padding:8px">{interview_time}</td></tr>
      <tr><td style="padding:8px;background:#f8f9fa;font-weight:bold">Location:</td><td style="padding:8px">{location}</td></tr>
    </table>
    <p><strong>Please bring:</strong></p>
    <ul>
      <li>All original identity documents</li>
      <li>Any evidence supporting your asylum claim</li>
      <li>This case number: <strong>{case_number}</strong></li>
      <li>Any witness statements</li>
    </ul>
    <p><strong style="color:#dc3545">Failure to attend without prior notice may result in your application being closed.</strong></p>
    """
    html = EMAIL_TEMPLATE.format(
        applicant_name=applicant_name,
        body=body,
        case_number=case_number,
        status='Interview Scheduled',
        date=datetime.now().strftime('%d %B %Y')
    )
    success, msg = send_email(applicant_email, subject, html)
    log_notification(case_number, 'email', applicant_email, subject, 'Interview scheduled', success, msg)
    return success, msg


# ------------------------------------------------------------------ #
# SMS (Twilio)
# ------------------------------------------------------------------ #

def send_sms(to_phone, message):
    """Send SMS via Twilio. Returns (success, message)."""
    if not config.SMS_CONFIGURED:
        return False, "SMS not configured. Add Twilio credentials to .env file."
    if not to_phone:
        return False, "No phone number provided."
    try:
        # Import only if available
        from twilio.rest import Client
        client = Client(config.TWILIO_SID, config.TWILIO_TOKEN)
        client.messages.create(body=message, from_=config.TWILIO_PHONE, to=to_phone)
        return True, "SMS sent."
    except ImportError:
        return False, "Twilio library not installed. Run: pip install twilio"
    except Exception as e:
        return False, f"SMS error: {str(e)}"


def send_status_sms(case_number, applicant_phone, new_status):
    """Send a short status SMS."""
    messages = {
        'Approved':    f"SA HOME AFFAIRS: Your asylum application {case_number} has been APPROVED. Visit your nearest Home Affairs office for further steps.",
        'Rejected':    f"SA HOME AFFAIRS: Your asylum application {case_number} has been REJECTED. You have 30 days to appeal. Visit Home Affairs for details.",
        'Pending Interview': f"SA HOME AFFAIRS: You are required for an interview for case {case_number}. Home Affairs will contact you with details.",
    }
    msg = messages.get(new_status, f"SA HOME AFFAIRS: Case {case_number} status updated to: {new_status}.")
    success, result = send_sms(applicant_phone, msg)
    log_notification(case_number, 'sms', applicant_phone, 'SMS', new_status, success, result)
    return success, result


# ------------------------------------------------------------------ #
# LOGGING
# ------------------------------------------------------------------ #

def log_notification(case_number, notif_type, recipient, subject, message, sent, error_msg=''):
    """Log a notification attempt to the database."""
    conn = get_db()
    conn.execute('''
        INSERT INTO notifications (case_number, type, recipient, subject, message, sent, error_message)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (case_number, notif_type, recipient, subject, message, 1 if sent else 0, error_msg))
    conn.commit()
    conn.close()


def get_notification_log(case_number=None, limit=50):
    """Get notification history."""
    conn = get_db()
    if case_number:
        rows = conn.execute(
            'SELECT * FROM notifications WHERE case_number = ? ORDER BY created_at DESC LIMIT ?',
            (case_number, limit)
        ).fetchall()
    else:
        rows = conn.execute(
            'SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?', (limit,)
        ).fetchall()
    conn.close()
    return rows
