import os
from dotenv import load_dotenv
from supabase import create_client, Client
from openai import OpenAI
from pinecone import Pinecone

load_dotenv()
supabase: Client = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY"))
openai_client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
pc = Pinecone(api_key=os.getenv("PINECONE_API_KEY"))
index = pc.Index("listings-index")

def build_embedding_text(listings:dict)-> str:
    parts = ['נכס להשכרה ']
    if listings.get('city'):
        parts.append(f"עיר{listings['city']}")
    if listings.get('neighborhood'):
        parts.append(f"שכונה: {listings['neighborhood']}")
    if listings.get('street'):
        parts.append(f"רחוב/אזור: {listings['street']}")

    if listings.get('price'):
        parts.append(f"מחיר חודשי: {listings['price']} ש\"ח")
    if listings.get('rooms'):
        parts.append(f"חדרים: {listings['rooms']}")
    if listings.get('sqm'):
        parts.append(f"שטח: {listings['sqm']} מ\"ר")


    floor = listings.get('floor')
    total_floors = listings.get('total_floors')
    if floor and total_floors:
        parts.append(f"קומה: {floor} מתוך {total_floors}")
    elif floor:
        parts.append(f"קומה: {floor}")

    amenities = listings.get('amenities')
    if amenities and isinstance(amenities, list) and len(amenities) > 0:
        # ניקוי רווחים ומחיקת מאפיינים ריקים
        cleaned_amenities = [str(a).strip() for a in amenities if str(a).strip()]
        if cleaned_amenities:
            parts.append(f"מאפיינים: {', '.join(cleaned_amenities)}")

    description = listings.get('description')
    if description:
        # קריסה של רווחים כפולים וירידות שורה לרווח אחד נקי
        clean_desc = " ".join(str(description).split())
        parts.append(f"תיאור מודעה: {clean_desc}")

    if listings.get('external_id'):
        parts.append(f"מזהה מודעה: {listings['external_id']}")

    return "\n".join(parts)


def process_and_upload_embeddings():
    print("1️⃣ Fetching listings from Supabase...")

    # שים לב: אנחנו מושכים רק את העמודות שאנחנו צריכים בשביל הטקסט, לא את התמונות!
    response = supabase.table("listings").select(
        "external_id, city, neighborhood, street, price, rooms, sqm, floor, total_floors, amenities, description"
    ).execute()

    listings = response.data

    if not listings:
        print("No listings found in Supabase!")
        return

    print(f"✅ Found {len(listings)} listings. \n2️⃣ Starting OpenAI embedding process...")

    vectors_to_upsert = []  # ה"דלי" שלנו

    for i, listing in enumerate(listings):
        text_to_embed = build_embedding_text(listing)
        if i == 0:
            print("\n🔍 --- Dry Run: דוגמה לטקסט שיישלח ל-OpenAI --- 🔍\n")
            print(text_to_embed)
            print("\n------------------------------------------------\n")

            # מחכים לאישור ממך לפני שממשיכים הלאה
            user_approval = input("האם הטקסט נראה טוב? להמשיך בשיגור? (y/n): ")
            if user_approval.lower() != 'y':
                print("🛑 עצרנו את הריצה. לך לתקן את הקוד ותחזור כשמוכן.")
                return # עוצר את כל הפונקציה ויוצא

            print("🚀 ממשיכים בכל הכוח! מתחילים לעבד את כל הדירות...\n")
        try:
            # שליחה ל-OpenAI להמרת הטקסט ל-1536 מספרים
            res = openai_client.embeddings.create(
                input=text_to_embed,
                model="text-embedding-3-small"
            )
            embedding = res.data[0].embedding

            # אריזה בפורמט הנוקשה של Pinecone
            vectors_to_upsert.append({
                "id": str(listing['external_id']),
                "values": embedding
            })

            # מנגנון ה-Batching: כשהדלי מגיע ל-100, שולחים ומרוקנים
            if len(vectors_to_upsert) >= 100:
                index.upsert(vectors=vectors_to_upsert)
                print(f"🚀 Uploaded batch! Progress: {i + 1} / {len(listings)}")
                vectors_to_upsert = []

        except Exception as e:
            print(f"❌ Error processing listing {listing.get('external_id')}: {e}")

    # בדיקת שאריות בדלי בסוף הלולאה
    if vectors_to_upsert:
        index.upsert(vectors=vectors_to_upsert)
        print(f"🚀 Uploaded final batch! Progress: {len(listings)} / {len(listings)}")

    print("🎯 BOOM! All embeddings successfully generated and uploaded to Pinecone!")


if __name__ == "__main__":
    process_and_upload_embeddings()