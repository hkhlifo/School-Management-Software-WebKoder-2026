# Set up your school's email address

This guide is for the school administrator and the person who manages the school's domain. It explains how to let WebKoder send email to parents from your school's own address, such as `office@yourschool.edu.in`.

WebKoder sends nothing until the address passes every check. This proves that the domain is yours and stops anyone else from using it.

## Option A: your school has its own domain

### 1. Register the address

1. Sign in as a school administrator.
2. Open Communications, then Email senders.
3. Enter:
   - **Display name**: what parents see, such as "Example School Office"
   - **From address**: an address on your domain
   - **Reply-To** (optional): where replies go. It must be on the same domain. Without it, replies go to the From address, so use a mailbox that someone reads.
4. Choose "Register sender".

Gmail, Outlook, Yahoo and other public addresses cannot be used. One domain can belong to only one school in WebKoder.

### 2. Add four DNS records

The page now shows four records. Add them where your domain is managed, for example at GoDaddy, Cloudflare or your web host.

| Type | Name | Value | Purpose |
| --- | --- | --- | --- |
| TXT | `_webkoder-ses.yourschool.edu.in` | `webkoder-ses-verification=…` | Proves that the domain is yours |
| CNAME | `…._domainkey.yourschool.edu.in` | `….dkim.amazonses.com` | Signs your email (1 of 3) |
| CNAME | `…._domainkey.yourschool.edu.in` | `….dkim.amazonses.com` | Signs your email (2 of 3) |
| CNAME | `…._domainkey.yourschool.edu.in` | `….dkim.amazonses.com` | Signs your email (3 of 3) |

Copy the names and values from the page. The ones above are only examples.

- Many providers add your domain to the name by themselves. If yours does, leave the domain out: enter `_webkoder-ses`, not `_webkoder-ses.yourschool.edu.in`.
- In Cloudflare, set the three CNAME records to "DNS only".
- These records do not change your website or your existing mailboxes. Do not change your MX records.

### 3. Check the status

Choose "Check status" on the same page. DNS changes often work within an hour and can take up to 72 hours. WebKoder also checks by itself every hour once email is running.

The address is ready when all four checks pass and the status is "verified":

| Check | If it does not pass |
| --- | --- |
| School ownership record found | Check the TXT record |
| Domain verified by Amazon SES | Check the three CNAME records |
| DKIM signing active | Check the three CNAME records |
| School sending account ready | Contact WebKoder support |

If you have more than one address, choose "Make default" on the one to use.

### 4. Keep the records

Leave all four records in place. If one is removed, sending stops until it is back.

## Option B: your school has no domain

If WebKoder offers it, the Email senders page also shows "Use a WebKoder address". You get an address such as `office@yourschool.<WebKoder mail domain>`.

1. Add a contact email to your school profile first. Replies from parents go there.
2. Choose the display name and the first part of the address.
3. Choose "Register WebKoder address".

WebKoder adds the DNS records for you. The same checks must pass before email is sent.

## Recommended: a DMARC record

DMARC tells other mail systems what to do with fake email that uses your domain. Gmail and Yahoo require it from large senders.

Look for a TXT record named `_dmarc.yourschool.edu.in`.

- If there is none, add one with the value `v=DMARC1; p=none; rua=mailto:<an address you read>`.
- If there is one, keep it.
- There must be only one. With two, mail systems ignore both.

## If it still does not work

- Wait an hour and choose "Check status" again.
- Look for a doubled name, such as `_webkoder-ses.yourschool.edu.in.yourschool.edu.in`. This happens when the provider adds the domain by itself.
- "This domain or a related domain is registered by another school" means that another school in WebKoder has claimed it. Contact WebKoder support.

## For the WebKoder team: managed addresses

1. Choose a subdomain used only for school email and set it as `SES_MANAGED_DOMAIN` for the API and the worker. An empty value turns the option off.
2. When a school registers, open its Email senders page and publish the four records shown in the WebKoder DNS zone.
3. Each school gets its own subdomain, `<school slug>.<managed domain>`, with its own ownership record and DKIM keys. Schools cannot type in a WebKoder domain themselves.
4. The DMARC record of the parent domain covers these subdomains, so make sure that there is exactly one.
