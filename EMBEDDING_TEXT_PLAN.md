# Embedding Text Plan (Real Estate Listings)

## Goal
Build one consistent, information-rich text per listing that will be sent to the embedding model.
The text should maximize semantic meaning for natural-language search (for example: "דירה מוארת לזוג עם כלב ליד רכבת").

## Available Input Fields
- `external_id`
- `source_url`
- `price`
- `city`
- `neighborhood`
- `street`
- `rooms`
- `floor`
- `total_floors`
- `sqm`
- `description`
- `amenities` (list)
- `images` (list, not used directly in semantic text)

## Core Principle
Use a **single deterministic template** for every listing:
- Same section order every time
- Explicit labels
- No missing-value noise
- Keep all high-signal facts

## Recommended Text Structure
Construct the final embedding text in this exact order:

1. **Title Line**
- `נכס להשכרה`

2. **Location Block**
- `עיר: <city>`
- `שכונה: <neighborhood>`
- `רחוב/אזור: <street>`

3. **Property Specs Block**
- `מחיר חודשי: <price> ש"ח`
- `חדרים: <rooms>`
- `שטח: <sqm> מ"ר`
- `קומה: <floor> מתוך <total_floors>`

4. **Amenities Block**
- `מאפיינים: <amenity_1>, <amenity_2>, ...`

5. **Description Block**
- `תיאור מודעה: <description>`

6. **Metadata (optional but useful)**
- `מזהה מודעה: <external_id>`

## Missing Value Rules
- If a value is missing, skip that line entirely.
- Do not inject placeholders like `None`, `לא ידוע`, `N/A`.
- If `amenities` is empty, skip the amenities line.
- If `description` is too short, still include it (unless empty).

## Normalization Rules Before Text Build
- `price`: integer only, then format with `ש"ח`.
- `rooms`: keep numeric form as scraped.
- `amenities`: deduplicate, strip whitespace.
- `description`: collapse extra spaces/newlines into single spaces.
- Keep Hebrew as-is (no translation).

## Example Output (Single Listing Text)
```text
נכס להשכרה
עיר: רחובות
שכונה: צפון מזרח העיר
רחוב/אזור: יעקב
מחיר חודשי: 5400 ש"ח
חדרים: 3
שטח: 90 מ"ר
קומה: 2 מתוך 4
מאפיינים: מיזוג, דוד שמש, מקלט בבניין
תיאור מודעה: דירה שמורה ומוארת, קרובה לתחבורה ציבורית, מתאימה לזוג או משפחה קטנה.
מזהה מודעה: yhqdoxm2
```

## Why This Works
- Combines structured fields + free text in one semantic vector.
- Preserves intent words from the seller (`description`).
- Keeps hard constraints searchable (`price`, `rooms`, `floor`, `sqm`).
- Stable format improves retrieval consistency.

## Suggested Next Step
Implement one function:
- Input: listing dict
- Output: final embedding text string (exactly in this format)

