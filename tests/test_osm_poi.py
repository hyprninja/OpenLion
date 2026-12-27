"""osm_poi.py: which places go in the points-of-interest database, and the database itself."""
import datetime
import contextlib
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from openlion import osm_poi  # noqa: E402
import small_town  # noqa: E402

CAFE, FUEL, CAMERA, SCHOOL_ZONE = 29, 5, osm_poi.CAMERA_CAT, osm_poi.ALERT_CAT["school_zone"]
X, Y = small_town.corner(1, 1)
KEPT = [osm_poi.CATEGORY_NAMES[c] for c in (CAFE, FUEL, CAMERA, SCHOOL_ZONE)]


def factory_database(path, categories):
    """A database laid out like the card's, with one factory POI that must go."""
    con = sqlite3.connect(path)
    con.executescript("""
        create table String_BaseAttributes (String_ID integer primary key autoincrement, Value text);
        create table Category_BaseAttributes (Category_ID integer, Name_String_ID integer);
        create table Icon_BaseAttributes (Icon_ID integer, Name_String_ID integer, Path_String_ID integer);
        create table Language_BaseAttributes (Language_ID integer, Language_String_ID integer);
        create table String_TranslationString_Relation (String_ID integer, Translation_String_ID integer);
        create table PredefinedStatement (ID integer, Statement text);
        create table DatabaseAttribute (ID integer, Value text);
        create table Category_ParentCategory_Relation (Category_ID integer, Parent_ID integer);
        create table PoiPartition_BaseAttributes (PoiPartition_ID integer);
        create table PoiPartition_Category_Relation (PoiPartition_ID integer, Category_ID integer);
        create table Poi_Relation (ID integer);
        create table Poi_VSegAttributes (ID integer);
        create table Poi_BaseAttributes (Poi_ID integer primary key autoincrement, PoiPartition_ID integer,
            Coordinate integer, Name_String_ID integer, Name text, PhoneNumber text);
        create table Poi_AddressAttributes (Poi_ID integer, HouseNumber_String_ID integer, Street_String_ID integer,
            Village_String_ID integer, City_String_ID integer, Region_String_ID integer, Country_String_ID integer,
            IsoCountry_String_ID integer, PhoneNumber_String_ID integer);
        create table Poi_AlertAttributes (Poi_ID integer, SpeedLimit integer, Direction integer, TimeStamp text,
            CameraType integer, FixtureStatus integer, Extra text);
        insert into PredefinedStatement values (1, 'select 1');
    """)
    for i, name in enumerate(categories, start=1):
        con.execute("insert into String_BaseAttributes values (?, ?)", (i, name))
        con.execute("insert into Category_BaseAttributes values (?, ?)", (100 + i, i))
    old = len(categories) + 1
    con.execute("insert into String_BaseAttributes values (?, 'FACTORY CAFE')", (old,))
    con.execute("insert into Poi_BaseAttributes values (1, 101, 0, ?, 'FACTORY CAFE', null)", (old,))
    con.commit()
    con.close()


class Database(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.factory, self.out = (os.path.join(folder.name, n) for n in ("factory.db3", "new.db3"))
        factory_database(self.factory, KEPT)

    def build(self, pois, **options):
        stats = osm_poi.build(pois, self.factory, self.out, **options)
        con = sqlite3.connect(self.out)
        self.addCleanup(con.close)
        return stats, con

    def test_places_replace_the_factorys(self):
        _, con = self.build([(CAFE, X, Y, {"name": "Café Ōtautahi", "phone": "+61 3 9670 4506", "addr:street": "Road 1"})],
                            areas=small_town.areas())
        name, phone, coordinate = con.execute("select Name, PhoneNumber, Coordinate from Poi_BaseAttributes").fetchone()
        self.assertEqual((name, phone), ("CAFE OTAUTAHI", "61396704506"))
        x, y = osm_poi.unmorton(coordinate)
        self.assertLessEqual(max(abs(x - X), abs(y - Y)), 1)
        address = con.execute(
            "select s.Value, c.Value, r.Value from Poi_AddressAttributes a "
            "join String_BaseAttributes s on s.String_ID = a.Street_String_ID "
            "join String_BaseAttributes c on c.String_ID = a.City_String_ID "
            "join String_BaseAttributes r on r.String_ID = a.Region_String_ID").fetchall()
        self.assertEqual(address, [("ROAD 1", "WESTVILLE", "VICTORIA")])
        self.assertEqual(osm_poi.compare_schema(self.factory, self.out), [])

    def test_what_is_left_out(self):
        stats, con = self.build([
            (CAFE, X, Y, {"name": "Corner Cafe"}), (CAFE, X + 1, Y, {"name": "corner cafe"}),    # node and building
            (CAFE, X, Y, {}), (FUEL, X, Y, {}), (CAFE, 0, 0, {"name": "Far Away"}),
            (3, X, Y, {"name": "A Church"})],               # a category this card doesn't have
            bbox=(X - 1000, Y - 1000, X + 1000, Y + 1000))
        names = [r[0] for r in con.execute("select Name from Poi_BaseAttributes order by Name")]
        self.assertEqual(names, ["CORNER CAFE", "PETROL STATION"])
        self.assertEqual([stats["skipped: " + why] for why in
                          ("duplicate", "no name", "outside the map", "category not on card")], [1, 1, 1, 1])

    def test_cameras_and_school_zones_go_in_the_cards_own_categories(self):
        _, con = self.build([], cameras=[{"x": X, "y": Y, "road": "Road 1", "speed": 60, "heading": 90, "type": 2}],
                            alerts=[{"x": X, "y": Y, "cat": "school_zone", "speed": 40}], today=datetime.date(2026, 12, 5))
        rows = con.execute("select PoiPartition_ID, SpeedLimit, Direction, TimeStamp, CameraType from Poi_BaseAttributes "
                           "join Poi_AlertAttributes using (Poi_ID) order by 1").fetchall()
        self.assertEqual(rows, [(103, 60, 90, "05-DEC-26", 2), (104, 40, None, "05-DEC-26", None)])

    def alert_rows(self, headings):
        _, con = self.build([], cameras=[{"x": X, "y": Y + 500 * k, "heading": h, "speed": 60, "type": 1, "road": None,
                                          "state": "VIC"} for k, h in enumerate(headings)])
        with contextlib.closing(con):       # Windows can't rebuild a database that's open
            return con.execute("select Name, Direction from Poi_BaseAttributes join Poi_AlertAttributes using (Poi_ID) "
                               "order by Coordinate").fetchall()

    def test_alerts_are_named_as_on_this_card(self):
        """"Camera" on MY10 and MY12, "CAMERA" from MY13 on."""
        self.assertEqual(self.alert_rows([90]), [("Camera", 90)])        # none on the card: the usual name
        with contextlib.closing(sqlite3.connect(self.factory)) as con:
            con.execute("insert into String_BaseAttributes values (99, 'CAMERA')")
            con.execute("insert into Poi_BaseAttributes values (2, ?, 0, 99, 'CAMERA', null)", (101 + KEPT.index("camera"),))
            con.commit()
        self.assertEqual(self.alert_rows([90]), [("CAMERA", 90)])

    def test_north_is_never_direction_0(self):
        """No factory card has an alert with direction 0: north-facing ones have no direction there."""
        self.assertEqual({d for _, d in self.alert_rows([0, 1, 180, 359, None])}, {1, 180, 359, None})

    def test_nothing_at_all_still_makes_a_sound_database(self):
        stats, con = self.build([])
        self.assertEqual(stats["pois"], 0)
        self.assertEqual(con.execute("pragma integrity_check").fetchone(), ("ok",))

    def test_an_unknown_factory_layout_is_refused(self):
        con = sqlite3.connect(self.factory)
        con.execute("delete from String_BaseAttributes where String_ID = 2")
        con.execute("update Category_BaseAttributes set Name_String_ID = 9 where Name_String_ID = 2")
        con.commit()
        con.close()
        with self.assertRaisesRegex(ValueError, "layout changed"):
            osm_poi.build([], self.factory, self.out)
        self.assertFalse(os.path.exists(self.out))


class Choice(unittest.TestCase):
    def test_categories(self):
        for tags, want in (({"amenity": "cafe"}, CAFE), ({"amenity": "fuel"}, FUEL), ({}, None),
                           ({"amenity": "parking"}, None), ({"amenity": "parking", "name": "Wilson"}, 13),
                           ({"amenity": "parking", "name": "Staff", "access": "private"}, None),
                           ({"leisure": "park"}, None), ({"tourism": "information", "information": "board"}, None)):
            with self.subTest(tags):
                self.assertEqual(osm_poi.category(tags), want)

    def test_phone_numbers(self):
        for raw, country, want in (("+61 3 9670 4506", "61", ("61396704506", "+(61)-3-96704506")),
                                   ("(03) 9670 4506; 0400 000 000", "61", ("61396704506", "+(61)-3-96704506")),
                                   ("13 12 13", "61", ("61131213", "+(61)-131213")),
                                   ("+64 9 379 0000", "64", ("6493790000", "+(64)-9-3790000")),
                                   ("+1 555 0100", "61", (None, None)), ("call us", "61", (None, None)), (None, "61", (None, None))):
            with self.subTest(raw):
                self.assertEqual(osm_poi.phone(raw, country), want)

    def test_text(self):
        self.assertEqual(osm_poi.text("  Zoë’s\tPlace "), "ZOE'S PLACE")
        self.assertEqual(len(osm_poi.text("x" * 500)), osm_poi.MAXLEN)
        self.assertIsNone(osm_poi.text("東京"))


if __name__ == "__main__":
    unittest.main()
