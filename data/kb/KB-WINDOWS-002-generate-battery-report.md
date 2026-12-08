---
id: KB-WINDOWS-002
title: How to Generate a Microsoft Windows Battery Report
category: End User Support
subcategory: Windows Diagnostics
content_type: diagnostic
status: approved
audience: Wiley Employees
supported_systems:
  - Microsoft Windows
source_type: confluence
---

# How to Generate a Microsoft Windows Battery Report

## Purpose

Windows includes a built-in battery reporting tool that can be used to troubleshoot reported battery-performance issues.

## Procedure

1. Right-click the **Start** menu.
2. Select **Command Prompt**.
3. Enter the following command and press **Enter**:

   ```cmd
   powercfg /batteryreport
   ```

4. The command generates a battery report and saves it in the current location as **battery-report.html**.
5. Browse to and open the report using the location displayed in the command output.
