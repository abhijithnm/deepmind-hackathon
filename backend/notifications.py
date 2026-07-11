import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import asyncio
import json

import os
from dotenv import load_dotenv

load_dotenv()

# Email Configuration
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587
SENDER_EMAIL = os.environ.get("SMTP_USER", "default@example.com")
SENDER_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
RECIPIENT_EMAILS = ["abhimanjakal@gmail.com", "sreekanthmkv@gmail.com"]

async def send_escalation_email(escalation_summary: dict):
    """
    Sends an escalation email using the provided credentials asynchronously.
    """
    def _send_email():
        msg = MIMEMultipart("alternative")
        msg["Subject"] = f"🚨 URGENT ESCALATION: Incident {escalation_summary.get('incident_id')} on {escalation_summary.get('service')}"
        msg["From"] = SENDER_EMAIL
        msg["To"] = ", ".join(RECIPIENT_EMAILS)

        # Format attempted fixes
        fixes_html = ""
        for fix in escalation_summary.get("attempted_fixes", []):
            fixes_html += f"<li><b>{fix.get('fix_type')}</b>: {fix.get('rationale')} - <i>{fix.get('result')}</i></li>"
        
        if not fixes_html:
            fixes_html = "<li>None</li>"

        # Format current metrics
        metrics = escalation_summary.get("current_metrics", {})
        metrics_html = f"<ul><li>Error Rate: {metrics.get('error_rate')}%</li><li>Latency: {metrics.get('latency_ms')}ms</li><li>CPU: {metrics.get('cpu_pct')}%</li></ul>"

        # Build HTML content
        html_content = f"""
        <html>
        <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
            <h2 style="color: #d9534f;">🚨 System Escalation Required</h2>
            
            <p><strong>Incident ID:</strong> {escalation_summary.get('incident_id')}</p>
            <p><strong>Service:</strong> {escalation_summary.get('service')}</p>
            <p><strong>Severity:</strong> <span style="color: #d9534f; font-weight: bold;">HIGH</span></p>

            <h3>Root Cause Hypothesis</h3>
            <p><b>{escalation_summary.get('root_cause_hypothesis', 'Unknown')}</b></p>
            <p><i>{escalation_summary.get('root_cause_detail', '')}</i></p>
            
            <h3>Attempted Automated Fixes</h3>
            <ul>
                {fixes_html}
            </ul>

            <h3>Current Status</h3>
            {metrics_html}

            <hr/>
            <p><b>Recommendation:</b> {escalation_summary.get('recommendation')}</p>
            <br>
            <p style="font-size: 12px; color: #777;">This is an automated message from the Incident Response Orchestrator.</p>
        </body>
        </html>
        """

        part = MIMEText(html_content, "html")
        msg.attach(part)

        try:
            # Connect to SMTP server
            server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
            server.starttls()
            # Login
            server.login(SENDER_EMAIL, SENDER_PASSWORD)
            # Send Email
            server.sendmail(SENDER_EMAIL, RECIPIENT_EMAILS, msg.as_string())
            server.quit()
            print(f"Escalation email sent successfully for {escalation_summary.get('incident_id')}")
            return True
        except Exception as e:
            print(f"Failed to send email: {e}")
            return False

    # Run the blocking SMTP logic in a separate thread so it doesn't block the async event loop
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _send_email)
