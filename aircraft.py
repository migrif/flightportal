"""Works out what each aircraft is: jet, prop, helicopter or rescue helicopter.

OpenSky's own category field is empty for most aircraft, so the type and owner
are looked up by hex code on hexdb.io (plain HTTP, which the ESP32 handles
quickly). types.txt lists the ICAO type codes of helicopters (H) and jets (J).
"""

JET, PROP, HELICOPTER, RESCUE = "jet", "prop", "helicopter", "rescue"

# Words in the owner's name, or at the start of the callsign, that mean rescue
_RESCUE_OWNERS = ("RESCUE", "GCH AVIATION", "GARDEN CITY HELI", "LIFE FLIGHT", "LIFEFLIGHT",
                  "HELI OTAGO", "HELICOPTERS OTAGO", "AMBULANCE", "WESTPAC", "AIR EVAC")
_RESCUE_CALLSIGNS = ("RESCUE", "RSCU", "LIFE", "WESTPAC", "HEMS")

# ICAO airline prefix -> name, 10 characters at most to fit the display
_AIRLINES = {
    "ANZ": "Air NZ", "JST": "Jetstar", "QFA": "Qantas", "QLK": "QLink", "VOZ": "Virgin Aus",
    "UAE": "Emirates", "SIA": "Singapore", "CPA": "Cathay", "CSN": "China Sth", "CES": "China East",
    "CCA": "Air China", "CAL": "China Air", "QTR": "Qatar", "FJI": "Fiji Air", "MAS": "Malaysia",
    "THA": "Thai", "KAL": "Korean Air", "JAL": "Japan Air", "ANA": "ANA", "UAL": "United",
    "AAL": "American", "DAL": "Delta", "ACA": "Air Canada", "HAL": "Hawaiian", "BAW": "British A",
    "AIC": "Air India", "EVA": "EVA Air", "PAL": "Philippine", "HVN": "Vietnam", "THY": "Turkish",
    "ETD": "Etihad", "DLH": "Lufthansa", "AFR": "Air France", "KLM": "KLM", "SDA": "Sounds Air",
    "RLK": "Air Nelson", "CVA": "Air Chathm", "FDX": "FedEx", "UPS": "UPS", "DHK": "DHL",
    "TMN": "Tasman Cgo", "AWK": "Airwork", "KIW": "NZ Air Frc", "RZO": "SATA", "TFX": "Toll",
}

_known = {}  # hex -> (type code, is rescue); type is "" when hexdb does not know it


def airline(callsign):
    """Airline name, or '' for private aircraft."""
    if len(callsign) > 3 and callsign[3].isdigit():
        return _AIRLINES.get(callsign[:3], "")
    return ""


def _listed(type_code):
    """'H' helicopter, 'J' jet, or None."""
    word = " " + type_code + " "
    with open("/types.txt") as f:
        for line in f:
            if word in line:
                return line[0]
    return None


def classify(type_code, rescue, callsign):
    if type_code:
        listed = _listed(type_code)
        if listed == "J":
            return JET
        if listed is None:
            return PROP
        helicopter = True
    else:
        # New Zealand registers helicopters as ZK-H.. and ZK-I..
        helicopter = len(callsign) == 5 and callsign[:3] in ("ZKH", "ZKI")
    for prefix in _RESCUE_CALLSIGNS:
        if callsign.startswith(prefix):
            return RESCUE
    if helicopter:
        return RESCUE if rescue else HELICOPTER
    # Type unknown: airline flight numbers are most likely jets
    return JET if len(callsign) > 3 and callsign[3].isdigit() else PROP


def lookup(session, hex_code):
    """(type code, is rescue) for an aircraft. Network errors are raised."""
    if hex_code in _known:
        return _known[hex_code]
    with session.get("http://hexdb.io/api/v1/aircraft/" + hex_code, timeout=5) as r:
        status = r.status_code
        if status == 200:
            data = r.json()
            owner = (data.get("RegisteredOwners") or "").upper()
            result = (data.get("ICAOTypeCode") or "",
                      any(name in owner for name in _RESCUE_OWNERS))
        elif status == 404:
            result = ("", False)
        else:
            raise RuntimeError("hexdb status %d" % status)
    if len(_known) >= 150:
        _known.clear()
    _known[hex_code] = result
    return result
