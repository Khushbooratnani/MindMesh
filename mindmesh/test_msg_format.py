from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

msg = EmailMessage()
msg['Subject'] = 'MindMesh — Verify Your Email'
msg['From'] = formataddr(('MindMesh', 'parthborle@gmail.com'))
msg['To'] = 'test@example.com'
msg['Date'] = formatdate(localtime=True)
msg['Message-ID'] = make_msgid(domain='gmail.com')
msg.set_content('Test body')
print(msg.as_string())
