# Request for Amazon SES production access

A draft for the AWS account owner to complete and send. Replace every `<...>`. Do not commit the completed version, because this repository is public.

## Where things stand

- AWS denied the first request. On 28 December 2026 the account still had no production access. The support case shows "Resolved", which means closed, not approved.
- The reason is in AWS's last reply to that case. Only the account owner can read it, in the AWS Support Center.
- In the sandbox, SES delivers only to verified addresses, up to 200 emails in 24 hours.
- No code change is needed after approval. The worker checks the account before every pass.

## Before you send it

1. Read AWS's reply and answer its exact question first.
2. Make sure the website in the request is public. It should describe WebKoder and show contact details, a privacy policy and terms.
3. Keep exactly one DMARC record on the sending domain.
4. Create the CloudWatch alarms (see section 3 of the [operations runbook](email-operations-runbook.md)). The text below says that they exist.
5. Work out the volume you need: parents with email × emails per parent on a busy day. Ask for what the first schools need, not for the final goal.

## How to send it

If the old case still accepts a reply, answer there. If not, open the SES console in the sending region, go to "Account dashboard" and choose "Request production access". Mail type: **Transactional**.

## Text to send

> Hello,
>
> We are asking you to review our request for production access again, in region `<region>`. `<One or two sentences that answer the reason AWS gave.>`
>
> **Who we are.** WebKoder (`<website>`) is school management software. Schools use it for attendance, fees, homework, exams and results. Our customers are schools in India.
>
> **What we send.** Only messages about a parent's own child or the child's school:
>
> - confirmation of the parent's email address
> - absence and late arrival alerts
> - fee reminders, payment receipts and refund notices
> - new, changed or cancelled homework
> - exam timetables and a notice that results are ready (marks are never in the email)
> - announcements from the school, such as a holiday
>
> We send no marketing and no email for third parties.
>
> **Who receives it.** Parents and guardians of enrolled students. The school records their address when the child is admitted. We never buy, rent or collect lists. A parent must confirm the address through a one-time link before any other email is sent to it. The school must also have given that parent permission to receive notifications about the child.
>
> **How recipients opt out.** Every school message links to a page where the parent can turn off each type of email. It also shows the school's contact details. The choice applies to the next email.
>
> **Bounces and complaints.** SES events reach us through SNS and SQS. After a permanent bounce or a complaint, we block that address for the school at once and drop its waiting emails. The SES account-level suppression list is also on. CloudWatch alarms warn us at a 5% bounce rate and a 0.1% complaint rate, and we can stop all sending with one setting.
>
> **Authentication.** Each school sends from a domain that it controls. We require proof of ownership through DNS and working DKIM before the first email, and we repeat the check every day. Each school has its own SES tenant, so its reputation is tracked separately. TLS is required.
>
> **Volume.** We will start with `<number>` school(s) and about `<number>` parents, or about `<number>` emails a day and `<number>` per second at the busiest time. We will add schools one at a time while bounce and complaint rates stay low. Our software keeps each school under a daily limit and keeps the account under your quota and send rate.
>
> We ask for a quota of `<number>` emails in 24 hours and `<number>` per second.
>
> An example of our email:
>
> ```
> Subject: Rohan Rao was marked absent on 12 January 2027
>
> Dear Asha Rao,
>
> Rohan Rao (Class 5 - A) was marked absent on 12 January 2027.
>
> If you did not expect this, please contact the school.
>
> See the attendance record:
> https://portal.example.com/parent/attendance
>
> --
> Example School
> <school phone> | <school email>
> You get this email because Example School has you registered as a guardian.
> Choose which emails you get: https://portal.example.com/parent/preferences
> ```
>
> Please tell us if you need anything else.
>
> `<Name, role and contact details>`

## After AWS answers

- **Approved:** run `python -m app.cli.email_go_live_check`. It shows production access and the new quota. Then follow section 3 of the runbook.
- **More questions:** answer in the same case.
- **Denied again:** ask which part of the use case is the problem. Do not open a second AWS account to get around the decision.
