---
id: KB-MAIL-001
title: Mail Merge Issues and Solutions
category: End User Support
subcategory: Email and Productivity Troubleshooting
content_type: troubleshooting_reference
status: approved
audience: Wiley Employees
supported_systems:
  - Mail merge tools
source_type: confluence
---

# Mail Merge Issues and Solutions

This article covers common mail merge problems and their documented solutions.

## Issue: Formatting Errors

**Symptoms:** Fonts do not match, line spacing is broken, or personalization fields are incorrect.

**Solution:**
- Preview the email before sending.
- Ensure the template uses consistent formatting.
- Check that merge fields (such as `{{FirstName}}`) are correctly placed.

## Issue: Merge Fields Not Populating

**Symptoms:** Names, addresses or other fields appear blank or retain placeholder text.

**Solution:**
- Check the data source (such as Excel or Google Sheets) for missing values.
- Ensure field names match the merge tags exactly.

## Issue: Email Deliverability Problems

**Symptoms:** Emails go to spam or bounce.

**Solution:**
- Use a verified sender domain.
- Avoid spammy language (such as “Buy now!” or excessive exclamation marks).
- Limit the number of links and images.
- Ensure the email list is clean and up-to-date.

## Issue: Duplicate Emails

**Symptoms:** Recipients receive the same email multiple times.

**Solution:**
- Check the data source for duplicate entries.
- Use filters or deduplication tools before merging.

## Issue: Personalization Mistakes

**Symptoms:** Recipients receive incorrect names or other details.

**Solution:**
- Double-check the data source for accuracy.
- Preview a few emails before sending the full batch.

## Issue: Attachments Not Sending

**Symptoms:** Attachments are missing or are not personalized.

**Solution:**
- Ensure the mail merge tool supports attachments.
- Check that file paths are correct.
- For personalized attachments, use a tool that supports dynamic file linking.

## Issue: Limits on Number of Emails

**Symptoms:** Sending limits are reached, particularly with Gmail or Outlook.

**Solution:**
- Check the provider's daily sending limits.
- For larger campaigns, consider an email marketing platform.

## Issue: HTML Rendering Issues

**Symptoms:** Emails appear differently across devices or email clients.

**Solution:**
- Use responsive email templates.
- Test across platforms, including Gmail, Outlook and mobile devices.
