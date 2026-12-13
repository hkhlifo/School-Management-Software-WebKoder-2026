# Technical Architecture: 8. Mobile App Endpoints & Mobile Architecture (Parent & Staff)

## 1. Business Logic & User Flow

```mermaid
flowchart TD
    subgraph Parent Mobile App Flow
        P1[Parent Logs In via OTP] --> P2[Home: View Multiple Siblings & Outstanding Dues Badge]
        P2 --> P3[Select Child & View Installment Breakdown]
        P3 --> P4[One-Click Pay: Launch UPI Intent - PhonePe / GPay]
        P4 --> P5[Instant Push Notification & In-App Digital Receipt]
        P5 --> P6[Receipt Vault: Download Past Multi-Year Receipts as PDF]
    end
    
    subgraph Staff / Accountant Mobile App Flow
        S1[Accountant Logs In with Role PIN] --> S2[Live Dashboard: Today's Total Cash vs UPI Collections]
        S2 --> S3[On-the-Go Cash Collection: Event / Bus Stand]
        S3 --> S4[Connect Handheld Bluetooth 58mm/80mm Thermal Printer]
        S4 --> S5[Print Instant Offline Receipt & Sync with Staff Wallet]
        S5 --> S6[Defaulter Call Assistant: One-Tap WhatsApp / Dial with Notes]
    end
```

### Key Technical Considerations:
1. **Parent App Simplicity**: Designed for zero-friction experience: instant sibling switching, biometrics (Face ID/Fingerprint), offline caching of receipts, and direct UPI intent deep links.
2. **Accountant App Mobility**: Powers staff during school events, sports days, or transport depots to collect cash/cheques with native Bluetooth ESC/POS printing and offline sync queues.
3. **Optimized Mobile REST Endpoints**: Micro-payloads with low bandwidth consumption and pagination.

---

## 2. API Design for Mobile Apps

### 2.1 Parent Mobile Overview (Dues & Siblings)
- **Method**: `GET`
- **Route**: `/api/v1/mobile/parent/fee-summary`
- **Response**: `200 OK`
```json
{
  "children": [
    {
      "student_id": "8a9b0c1d-2e3f-4a5b-6c7d-8e9f0a1b2c3d",
      "student_name": "Aarav Sharma",
      "grade": "10-A",
      "total_outstanding": 16500.00,
      "next_due_date": "2026-11-10",
      "is_overdue": false,
      "pending_installments": [
        {
          "installment_id": "c1d2e3f4-a5b6-7c8d-9e0f-1a2b3c4d5e6f",
          "title": "Quarter 3 (Oct-Dec)",
          "due_date": "2026-11-10",
          "amount": 16500.00
        }
      ]
    }
  ]
}
```

### 2.2 Parent Receipts Vault
- **Method**: `GET`
- **Route**: `/api/v1/mobile/parent/students/{student_id}/receipts`
- **Response**: `200 OK`
```json
{
  "receipts": [
    {
      "receipt_id": "7b8c9d0e-1f2a-3b4c-5d6e-7f8a9b0c1d2e",
      "receipt_number": "SCH-REC-26-00492",
      "date": "2026-11-04",
      "amount": 15000.00,
      "channel": "PHONEPE_UPI_QR",
      "pdf_download_url": "https://cdn.schoolites.com/receipts/2026/SCH-REC-26-00492.pdf"
    }
  ]
}
```

### 2.3 Staff On-The-Go Cash Collection Endpoint
- **Method**: `POST`
- **Route**: `/api/v1/mobile/staff/collect-cash`
- **Request Payload**:
```json
{
  "student_id": "8a9b0c1d-2e3f-4a5b-6c7d-8e9f0a1b2c3d",
  "amount_tendered": 5000.00,
  "installment_ids": ["c1d2e3f4-a5b6-7c8d-9e0f-1a2b3c4d5e6f"],
  "bluetooth_printer_mac": "66:55:44:33:22:11"
}
```
- **Response**: `201 Created` (`{"receipt_number": "SCH-REC-26-00493", "esc_pos_hex": "1b40..."}`)

---

## 3. Frontend / Mobile Architecture (React Native / Flutter)

### Component Structure
```
apps/mobile/
├── src/screens/parent/
│   ├── ParentDuesOverviewScreen.tsx
│   ├── QuickUPIPaySheet.tsx
│   └── ReceiptVaultScreen.tsx
├── src/screens/staff/
│   ├── StaffCollectionPOSScreen.tsx
│   ├── BluetoothPrinterManager.tsx
│   └── DefaulterCallLogScreen.tsx
```
