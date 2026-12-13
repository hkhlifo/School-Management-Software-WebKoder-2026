from typing import Any, Dict, List, Optional

# Master reference for Indian States & Union Territories with ISO-3166-2:IN codes
INDIA_STATES: Dict[str, Dict[str, Any]] = {
    "IN-AN": {
        "name": "Andaman and Nicobar Islands",
        "type": "UT",
        "districts": [
            {"code": "IN-AN-NICOBAR", "name": "Nicobar"},
            {"code": "IN-AN-NORTH-MIDDLE", "name": "North and Middle Andaman"},
            {"code": "IN-AN-SOUTH", "name": "South Andaman"},
        ],
    },
    "IN-AP": {
        "name": "Andhra Pradesh",
        "type": "State",
        "districts": [
            {"code": "IN-AP-ANANTAPUR", "name": "Anantapur"},
            {"code": "IN-AP-CHITTOOR", "name": "Chittoor"},
            {"code": "IN-AP-EAST-GODAVARI", "name": "East Godavari"},
            {"code": "IN-AP-GUNTUR", "name": "Guntur"},
            {"code": "IN-AP-KRISHNA", "name": "Krishna"},
            {"code": "IN-AP-KURNOOL", "name": "Kurnool"},
            {"code": "IN-AP-NELLORE", "name": "Nellore"},
            {"code": "IN-AP-PRAKASAM", "name": "Prakasam"},
            {"code": "IN-AP-SRIKAKULAM", "name": "Srikakulam"},
            {"code": "IN-AP-VISAKHAPATNAM", "name": "Visakhapatnam"},
            {"code": "IN-AP-VIZIANAGARAM", "name": "Vizianagaram"},
            {"code": "IN-AP-WEST-GODAVARI", "name": "West Godavari"},
            {"code": "IN-AP-YSR", "name": "YSR Kadapa"},
        ],
    },
    "IN-AR": {
        "name": "Arunachal Pradesh",
        "type": "State",
        "districts": [
            {"code": "IN-AR-TAWANG", "name": "Tawang"},
            {"code": "IN-AR-WEST-KAMENG", "name": "West Kameng"},
            {"code": "IN-AR-ITANAGAR", "name": "Itanagar Capital Complex"},
            {"code": "IN-AR-PAPUM-PARE", "name": "Papum Pare"},
        ],
    },
    "IN-AS": {
        "name": "Assam",
        "type": "State",
        "districts": [
            {"code": "IN-AS-KAMRUP-METRO", "name": "Kamrup Metropolitan"},
            {"code": "IN-AS-DIBRUGARH", "name": "Dibrugarh"},
            {"code": "IN-AS-CACHAR", "name": "Cachar"},
            {"code": "IN-AS-JORHAT", "name": "Jorhat"},
        ],
    },
    "IN-BR": {
        "name": "Bihar",
        "type": "State",
        "districts": [
            {"code": "IN-BR-PATNA", "name": "Patna"},
            {"code": "IN-BR-GAYA", "name": "Gaya"},
            {"code": "IN-BR-BHAGALPUR", "name": "Bhagalpur"},
            {"code": "IN-BR-MUZAFFARPUR", "name": "Muzaffarpur"},
        ],
    },
    "IN-CH": {
        "name": "Chandigarh",
        "type": "UT",
        "districts": [
            {"code": "IN-CH-CHANDIGARH", "name": "Chandigarh"},
        ],
    },
    "IN-CT": {
        "name": "Chhattisgarh",
        "type": "State",
        "districts": [
            {"code": "IN-CT-RAIPUR", "name": "Raipur"},
            {"code": "IN-CT-BILASPUR", "name": "Bilaspur"},
            {"code": "IN-CT-DURG", "name": "Durg"},
        ],
    },
    "IN-DL": {
        "name": "Delhi",
        "type": "UT",
        "districts": [
            {"code": "IN-DL-CENTRAL", "name": "Central Delhi"},
            {"code": "IN-DL-EAST", "name": "East Delhi"},
            {"code": "IN-DL-NEW-DELHI", "name": "New Delhi"},
            {"code": "IN-DL-NORTH", "name": "North Delhi"},
            {"code": "IN-DL-SOUTH", "name": "South Delhi"},
            {"code": "IN-DL-WEST", "name": "West Delhi"},
        ],
    },
    "IN-GA": {
        "name": "Goa",
        "type": "State",
        "districts": [
            {"code": "IN-GA-NORTH-GOA", "name": "North Goa"},
            {"code": "IN-GA-SOUTH-GOA", "name": "South Goa"},
        ],
    },
    "IN-GJ": {
        "name": "Gujarat",
        "type": "State",
        "districts": [
            {"code": "IN-GJ-AHMEDABAD", "name": "Ahmedabad"},
            {"code": "IN-GJ-SURAT", "name": "Surat"},
            {"code": "IN-GJ-VADODARA", "name": "Vadodara"},
            {"code": "IN-GJ-RAJKOT", "name": "Rajkot"},
        ],
    },
    "IN-HR": {
        "name": "Haryana",
        "type": "State",
        "districts": [
            {"code": "IN-HR-GURUGRAM", "name": "Gurugram"},
            {"code": "IN-HR-FARIDABAD", "name": "Faridabad"},
            {"code": "IN-HR-AMBALA", "name": "Ambala"},
            {"code": "IN-HR-PANCHKULA", "name": "Panchkula"},
        ],
    },
    "IN-HP": {
        "name": "Himachal Pradesh",
        "type": "State",
        "districts": [
            {"code": "IN-HP-SHIMLA", "name": "Shimla"},
            {"code": "IN-HP-KANGRA", "name": "Kangra"},
            {"code": "IN-HP-MANDI", "name": "Mandi"},
            {"code": "IN-HP-KULLU", "name": "Kullu"},
        ],
    },
    "IN-JK": {
        "name": "Jammu and Kashmir",
        "type": "UT",
        "districts": [
            {"code": "IN-JK-SRINAGAR", "name": "Srinagar"},
            {"code": "IN-JK-JAMMU", "name": "Jammu"},
            {"code": "IN-JK-ANANTNAG", "name": "Anantnag"},
        ],
    },
    "IN-JH": {
        "name": "Jharkhand",
        "type": "State",
        "districts": [
            {"code": "IN-JH-RANCHI", "name": "Ranchi"},
            {"code": "IN-JH-EAST-SINGHBHUM", "name": "East Singhbhum (Jamshedpur)"},
            {"code": "IN-JH-DHANBAD", "name": "Dhanbad"},
        ],
    },
    "IN-KA": {
        "name": "Karnataka",
        "type": "State",
        "districts": [
            {"code": "IN-KA-BLR-URBAN", "name": "Bengaluru Urban"},
            {"code": "IN-KA-BLR-RURAL", "name": "Bengaluru Rural"},
            {"code": "IN-KA-MYS", "name": "Mysuru"},
            {"code": "IN-KA-MNG", "name": "Dakshina Kannada (Mangaluru)"},
            {"code": "IN-KA-BEL", "name": "Belagavi"},
            {"code": "IN-KA-HUB", "name": "Dharwad (Hubballi)"},
            {"code": "IN-KA-KLB", "name": "Kalaburagi"},
            {"code": "IN-KA-SHM", "name": "Shivamogga"},
            {"code": "IN-KA-TUM", "name": "Tumakuru"},
            {"code": "IN-KA-UDU", "name": "Udupi"},
            {"code": "IN-KA-DAV", "name": "Davanagere"},
            {"code": "IN-KA-BAL", "name": "Ballari"},
        ],
    },
    "IN-KL": {
        "name": "Kerala",
        "type": "State",
        "districts": [
            {"code": "IN-KL-TVM", "name": "Thiruvananthapuram"},
            {"code": "IN-KL-EKM", "name": "Ernakulam (Kochi)"},
            {"code": "IN-KL-KOZ", "name": "Kozhikode"},
            {"code": "IN-KL-TSR", "name": "Thrissur"},
        ],
    },
    "IN-LA": {
        "name": "Ladakh",
        "type": "UT",
        "districts": [
            {"code": "IN-LA-LEH", "name": "Leh"},
            {"code": "IN-LA-KARGIL", "name": "Kargil"},
        ],
    },
    "IN-MP": {
        "name": "Madhya Pradesh",
        "type": "State",
        "districts": [
            {"code": "IN-MP-BHOPAL", "name": "Bhopal"},
            {"code": "IN-MP-INDORE", "name": "Indore"},
            {"code": "IN-MP-GWALIOR", "name": "Gwalior"},
            {"code": "IN-MP-JABALPUR", "name": "Jabalpur"},
        ],
    },
    "IN-MH": {
        "name": "Maharashtra",
        "type": "State",
        "districts": [
            {"code": "IN-MH-MUM-CITY", "name": "Mumbai City"},
            {"code": "IN-MH-MUM-SUB", "name": "Mumbai Suburban"},
            {"code": "IN-MH-PUNE", "name": "Pune"},
            {"code": "IN-MH-NAGPUR", "name": "Nagpur"},
            {"code": "IN-MH-THANE", "name": "Thane"},
            {"code": "IN-MH-NASHIK", "name": "Nashik"},
            {"code": "IN-MH-AURANGABAD", "name": "Chhatrapati Sambhajinagar"},
        ],
    },
    "IN-MN": {
        "name": "Manipur",
        "type": "State",
        "districts": [
            {"code": "IN-MN-IMPHAL-EAST", "name": "Imphal East"},
            {"code": "IN-MN-IMPHAL-WEST", "name": "Imphal West"},
        ],
    },
    "IN-ML": {
        "name": "Meghalaya",
        "type": "State",
        "districts": [
            {"code": "IN-ML-EAST-KHASI", "name": "East Khasi Hills (Shillong)"},
            {"code": "IN-ML-WEST-GARO", "name": "West Garo Hills"},
        ],
    },
    "IN-MZ": {
        "name": "Mizoram",
        "type": "State",
        "districts": [
            {"code": "IN-MZ-AIZAWL", "name": "Aizawl"},
            {"code": "IN-MZ-LUNGLEI", "name": "Lunglei"},
        ],
    },
    "IN-NL": {
        "name": "Nagaland",
        "type": "State",
        "districts": [
            {"code": "IN-NL-KOHIMA", "name": "Kohima"},
            {"code": "IN-NL-DIMAPUR", "name": "Dimapur"},
        ],
    },
    "IN-OR": {
        "name": "Odisha",
        "type": "State",
        "districts": [
            {"code": "IN-OR-KHORDHA", "name": "Khordha (Bhubaneswar)"},
            {"code": "IN-OR-CUTTACK", "name": "Cuttack"},
            {"code": "IN-OR-SUNDARGARH", "name": "Sundargarh (Rourkela)"},
        ],
    },
    "IN-PY": {
        "name": "Puducherry",
        "type": "UT",
        "districts": [
            {"code": "IN-PY-PUDUCHERRY", "name": "Puducherry"},
            {"code": "IN-PY-KARAIKAL", "name": "Karaikal"},
        ],
    },
    "IN-PB": {
        "name": "Punjab",
        "type": "State",
        "districts": [
            {"code": "IN-PB-LUDHIANA", "name": "Ludhiana"},
            {"code": "IN-PB-AMRITSAR", "name": "Amritsar"},
            {"code": "IN-PB-JALANDHAR", "name": "Jalandhar"},
            {"code": "IN-PB-SAS-NAGAR", "name": "SAS Nagar (Mohali)"},
        ],
    },
    "IN-RJ": {
        "name": "Rajasthan",
        "type": "State",
        "districts": [
            {"code": "IN-RJ-JAIPUR", "name": "Jaipur"},
            {"code": "IN-RJ-JODHPUR", "name": "Jodhpur"},
            {"code": "IN-RJ-KOTA", "name": "Kota"},
            {"code": "IN-RJ-UDAIPUR", "name": "Udaipur"},
        ],
    },
    "IN-SK": {
        "name": "Sikkim",
        "type": "State",
        "districts": [
            {"code": "IN-SK-GANGTOK", "name": "Gangtok"},
            {"code": "IN-SK-NAMCHI", "name": "Namchi"},
        ],
    },
    "IN-TN": {
        "name": "Tamil Nadu",
        "type": "State",
        "districts": [
            {"code": "IN-TN-CHENNAI", "name": "Chennai"},
            {"code": "IN-TN-COIMBATORE", "name": "Coimbatore"},
            {"code": "IN-TN-MADURAI", "name": "Madurai"},
            {"code": "IN-TN-TIRUCHIRAPPALLI", "name": "Tiruchirappalli"},
            {"code": "IN-TN-SALEM", "name": "Salem"},
        ],
    },
    "IN-TG": {
        "name": "Telangana",
        "type": "State",
        "districts": [
            {"code": "IN-TG-HYDERABAD", "name": "Hyderabad"},
            {"code": "IN-TG-RANGAREDDY", "name": "Ranga Reddy"},
            {"code": "IN-TG-MEDCHAL", "name": "Medchal-Malkajgiri"},
            {"code": "IN-TG-WARANGAL", "name": "Warangal"},
        ],
    },
    "IN-TR": {
        "name": "Tripura",
        "type": "State",
        "districts": [
            {"code": "IN-TR-WEST-TRIPURA", "name": "West Tripura (Agartala)"},
        ],
    },
    "IN-UP": {
        "name": "Uttar Pradesh",
        "type": "State",
        "districts": [
            {"code": "IN-UP-LUCKNOW", "name": "Lucknow"},
            {"code": "IN-UP-KANPUR", "name": "Kanpur Nagar"},
            {"code": "IN-UP-GAUTAM-BUDDHA", "name": "Gautam Buddha Nagar (Noida)"},
            {"code": "IN-UP-VARANASI", "name": "Varanasi"},
            {"code": "IN-UP-PRAYAGRAJ", "name": "Prayagraj"},
            {"code": "IN-UP-AGRA", "name": "Agra"},
        ],
    },
    "IN-UT": {
        "name": "Uttarakhand",
        "type": "State",
        "districts": [
            {"code": "IN-UT-DEHRADUN", "name": "Dehradun"},
            {"code": "IN-UT-HARIDWAR", "name": "Haridwar"},
            {"code": "IN-UT-NAINITAL", "name": "Nainital"},
        ],
    },
    "IN-WB": {
        "name": "West Bengal",
        "type": "State",
        "districts": [
            {"code": "IN-WB-KOLKATA", "name": "Kolkata"},
            {"code": "IN-WB-NORTH-24-PARGANAS", "name": "North 24 Parganas"},
            {"code": "IN-WB-HOWRAH", "name": "Howrah"},
            {"code": "IN-WB-DARJEELING", "name": "Darjeeling"},
        ],
    },
}


class GeographyService:
    @staticmethod
    def get_states() -> List[Dict[str, Any]]:
        return [
            {"code": code, "name": data["name"], "type": data["type"]}
            for code, data in sorted(INDIA_STATES.items(), key=lambda x: x[1]["name"])
        ]

    @staticmethod
    def get_districts(state_code: str) -> List[Dict[str, str]]:
        st = INDIA_STATES.get(state_code.upper())
        if not st:
            return []
        return st["districts"]

    @staticmethod
    def is_valid_state(state_code: Optional[str]) -> bool:
        if not state_code:
            return False
        return state_code.upper() in INDIA_STATES

    @staticmethod
    def is_valid_district(state_code: Optional[str], district_code: Optional[str]) -> bool:
        if not state_code or not district_code:
            return False
        st = INDIA_STATES.get(state_code.upper())
        if not st:
            return False
        d_code = district_code.upper()
        return any(d["code"] == d_code for d in st["districts"])
