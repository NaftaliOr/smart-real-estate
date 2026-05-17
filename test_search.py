import os
from dotenv import load_dotenv
from supabase import create_client, Client
from openai import OpenAI
from pinecone import Pinecone

load_dotenv()

# אתחול החיבורים
supabase: Client = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY"))
openai_client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
pc = Pinecone(api_key=os.getenv("PINECONE_API_KEY"))
index = pc.Index("listings-index")


def search_apartments():
    print("\n🏠 --- מנוע חיפוש סמנטי מבוסס AI --- 🏠\n")
    user_query = input("תאר לי במילים שלך איזו דירה אתה מחפש:\n> ")

    if not user_query:
        print("לא הוקלד חיפוש.")
        return

    print("\n🔍 חושב... (ממיר את החיפוש לווקטור ומחפש התאמות)...\n")

    try:
        # 1. הפיכת החיפוש של המשתמש לווקטור
        res = openai_client.embeddings.create(
            input=user_query,
            model="text-embedding-3-small"
        )
        query_embedding = res.data[0].embedding

        # 2. חיפוש ב-Pinecone את 3 הדירות הכי קרובות
        search_results = index.query(
            vector=query_embedding,
            top_k=5,
            include_metadata=False  # אין לנו מטא-דאטה, רק ID
        )

        matches = search_results.get('matches', [])

        if not matches:
            print("לא נמצאו התאמות ב-Pinecone.")
            return

        # חילוץ מספרי תעודות הזהות (IDs) של הדירות המנצחות ורמת ההתאמה (Score)
        matched_ids = [match['id'] for match in matches]
        scores = {match['id']: match['score'] for match in matches}

        # 3. שליפת הפרטים המלאים מ-Supabase לפי ה-IDs שמצאנו
        response = supabase.table("listings") \
            .select("external_id, city, neighborhood, price, rooms, description, source_url") \
            .in_("external_id", matched_ids) \
            .execute()

        listings = response.data

        # הדפסת התוצאות בצורה יפה
        print(f"🎯 הנה 3 הדירות שהכי מתאימות לבקשה שלך:\n" + "=" * 50)

        for listing in listings:
            list_id = str(listing['external_id'])
            # Score הוא מספר בין 0 ל-1, נהפוך לאחוזים
            match_percentage = round(scores[list_id] * 100, 1)

            print(f"✨ התאמה: {match_percentage}%")
            print(f"📍 {listing.get('city', 'לא ידוע')} | שכונת {listing.get('neighborhood', 'לא ידוע')}")
            print(f"💰 מחיר: {listing.get('price', 'לא צוין')} ש\"ח | 🛏️ חדרים: {listing.get('rooms', 'לא צוין')}")
            print(f"📝 תיאור המתווך/בעל הנכס: {listing.get('description', '')[:150]}...")  # מדפיס רק 150 תווים ראשונים
            print(f"🔗 לינק ליד2: {listing.get('source_url', 'אין לינק')}")
            print("-" * 50)

    except Exception as e:
        print(f"❌ חלה שגיאה במהלך החיפוש: {e}")


if __name__ == "__main__":
    search_apartments()