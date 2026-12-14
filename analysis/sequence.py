from .xg import *
from .xt import *
from .possessions import *
from .events import * 
from .utils import * 

def sequence_starting_location(match, sequence):
    starting_possesion = sequence["Possessions"][0]
    return possession_starting_location(match, starting_possesion)

def sequence_ending_location(match, sequence):
    ending_possesion = sequence["Possessions"][-1]
    return possession_ending_location(match, ending_possesion)

def players_in_sequence(match, sequence):
    players = []
    players_names = []

    for possession in sequence["Possessions"]:
        player_name = possession["Player"]
        if player_name not in players_names:
            players_names.append(player_name)
            players.append(match.get_player(player_name))

    return players

def is_player_in_sequence(sequence, player):
    player_name = player
    if( str(type(player))) == "<class 'FootballMatchAnalysis.objects.player.Player'>":
        player_name = f"Player{player.name}"

    seen = False
    for possession in sequence["Possessions"]:
        if possession["Player"] == player_name:
            seen = True

    return seen

def events_in_sequence(match, sequence, shave_ends=True):
    start = sequence["StartFrame"]
    end = sequence["EndFrame"]
    team = sequence["Team"]
    events = match.events

    sequence_events = events[(
        (
            (events["Start Frame"] >= start) 
            | 
            (events["End Frame"] >= start)
        ) 
        & 
        (
            (events["Start Frame"] <= end)
            |
            (events["End Frame"] <= end)
        )
    )]

    if shave_ends:
        #Shave End
        for idx in range(len(sequence_events)):
            e = sequence_events.iloc[-1-idx]
            if e["Team"] == team:
                break

            shave = ["RECOVERY", "PASS", "BALL LOST"]
            if e["Type"] in shave:
                continue
            else: 
                break

        if idx > 0:
            sequence_events = sequence_events.iloc[0: len(sequence_events) - idx]

        #Shave Start
        for idx in range(len(sequence_events)):
            e = sequence_events.iloc[idx]
            if e["Team"] == team:
                break

        if idx > 0:
            sequence_events = sequence_events.iloc[idx: len(sequence_events)]

    return sequence_events

def sequence_start(match, sequence):
    events = events_in_sequence(match, sequence)
    final_event = events.iloc[0]
    return f"{final_event['Type']}/{final_event['Subtype']}"

def sequence_end(match, sequence):
    events = events_in_sequence(match, sequence)
    final_event = events.iloc[-1]
    return f"{final_event['Type']}/{final_event['Subtype']}"

def sequence_xg(match, sequence):
    events = events_in_sequence(match, sequence)
    team = sequence['Team']
    final_event = events.iloc[-1]
    xg = 0
    if final_event["Type"] == "SHOT":

        invert = False
        if team != match.team_attacking_right():
            invert = True

        try:
            xg = get_xg((final_event["Start X"], final_event["Start Y"]), invert=invert)
        except:
            xg = get_xg((final_event["Start X"] + .1, final_event["Start Y"] + .1), invert=invert)

    return xg

def sequence_xt(match, sequence):
    events = events_in_sequence(match, sequence)
    team = sequence['Team']
    final_event = events.iloc[-1]

    invert = False
    if team != match.team_attacking_right():
        invert = True
        
    xt = 0
    try:
        xt = get_xt((final_event["Start X"], final_event["Start Y"]), invert=invert)
    except:
        xt = get_xt((final_event["Start X"] + .1, final_event["Start Y"] + .1), invert=invert)

    return xt

def sequence_from_event(match, event):
    sequences = match.sequences
    event_start = event["Start Frame"]
    
    for sequence in sequences:
        start = sequence["StartFrame"]
        end = sequence["EndFrame"]

        if event_start >= start and event_start <= end:
            return sequence
            
def sequence_stats(match, sequence):
    stats = {
        "Starting Third": None,
        "Starts In Box": False,
        "Ending Third": None,
        "Reaches Middle Third": False,
        "Time to Reach Middle Third" : 0,
        "Actions to Reach Middle Third" : 0,
        "How was Middle Third Entered" : None,
        "Lane to Enter Middle Third From" : None,
        "Bypasses Middle Third": False,
        "Reaches Final Third": False,
        "Time to Reach Final Third" : 0,
        "Actions to Reach Final Third" : 0,
        "How was Final Third Entered" : None,
        "Lane to Enter Final Third From" : None,
        "Reaches Box": False,
        "Time to Reach Box" : 0,
        "Actions to Reach Box" : 0,
        "Who Entered the Box" : [],
        "Lanes to Enter the Box" : [],
        "How Was the Box Entered" : "",
        "Lane to Enter Box From" : None,
        "Ended in a Shot": False,
        "Ended in a Goal": False,
        "Number of Passes" : 0,
        "Number of Short Passes" : 0,
        "Number of Medium Passes" : 0,
        "Number of Long Passes" : 0,
        "Number of Back Passes" : 0,
        "Number of Lateral Passes" : 0,
        "Number of Forward Passes" : 0,
        "Players Involved" : [],
        "Number of Carries" : 0
    }

    team = sequence['Team']

    is_attacking_right = False
    if str(team) == str(match.team_attacking_right()):
        is_attacking_right = True
    
    # Where does the Sequence Start
    start = sequence_starting_location(match, sequence)
    stats["Starting Third"] = get_third(start, is_attacking_right)
    if stats["Starting Third"] == "Middle":
        stats["Reaches Middle Third"] = True
    elif stats["Starting Third"] == "Final":
        stats["Reaches Final Third"] = True
        if is_in_attacking_box(start, is_attacking_right):
            stats["Starts In Box"] = True

    possessions = sequence["Possessions"]
    carries = []
    for possession in possessions:
        poss = possession_to_event(match, possession)
        if poss is not None and poss["Subtype"] is not None and "CARRY" in poss["Subtype"]:
            carries.append(poss)
    carries = pd.DataFrame(carries)

    # Review of events in Sequence
    events = events_in_sequence(match, sequence)
    events = pd.concat([events, carries], ignore_index=False)
    events = events.sort_values(by="Start Frame", ascending=True)

    start_time = None
    last_controlled_point = None
    for i, event in events.iterrows():
        if event["Team"] != team or str(event["From"]) == "nan":
            continue

        if event["From"] not in stats["Players Involved"]:
            stats["Players Involved"].append(event["From"])

        #Review Passes, Miss-Passes and Carries
        has_endpoint = False
        if (event["Type"] == "PASS") or (event["Type"] == "BALL LOST" and event["Subtype"] == "INTERCEPTION"):
            has_endpoint = True
            stats["Number of Passes"] = stats["Number of Passes"] + 1

            distance = pass_distance(event)
            if distance < 15: 
                stats["Number of Short Passes"] = stats["Number of Short Passes"] + 1
            elif distance >= 15 and distance < 30: 
                stats["Number of Medium Passes"] = stats["Number of Medium Passes"] + 1
            else:
                stats["Number of Long Passes"] = stats["Number of Long Passes"] + 1

            direction = pass_direction(event, is_attacking_right)
            if direction == "Back": 
                stats["Number of Back Passes"] = stats["Number of Back Passes"] + 1
            elif direction == "Lateral": 
                stats["Number of Lateral Passes"] = stats["Number of Lateral Passes"] + 1
            elif direction == "Forward": 
                stats["Number of Forward Passes"] = stats["Number of Forward Passes"] + 1
        elif "CARRY" in str(event["Subtype"]): 
            has_endpoint = True
            stats["Number of Carries"] = stats["Number of Carries"] + 1

        #Review Progression
        if start_time is None:
            start_time = event["Start Frame"]

        current_time = event["Start Frame"]
        point = (event["Start X"], event["Start Y"])
        lane = what_lane(point)
        if has_endpoint:
            point = (event["End X"], event["End Y"])
            current_time = event["End Frame"]

        e_type = ""
        if event["Type"] == "POSSESSION":
            e_type = "Dribble"
        else:
            if "Corner" in str(event["Details"]) or "Throw" in str(event["Details"]) or "Free" in str(event["Details"]):
                e_type = "Set Piece"
            elif event["Type"] == "CROSS":
                e_type = "Cross"
            elif event["Type"] == "DEEP BALL":
                e_type = "Long Ball"
            else:
                e_type = "Pass"
        
        current_third = get_third(point, is_attacking_right)
        
        if event["Type"] in ["POSSESSION", "PASS"]:
            last_controlled_point = point
            if current_third == "Defensive":
                if stats["Reaches Middle Third"] == False:
                    stats["Actions to Reach Middle Third"] = stats["Actions to Reach Middle Third"] + 1
                if stats["Reaches Final Third"] == False:
                    stats["Actions to Reach Final Third"] = stats["Actions to Reach Final Third"] + 1
            elif current_third == "Middle":
                if stats["Reaches Middle Third"] == False:
                    stats["Reaches Middle Third"] = True
                    stats["Actions to Reach Middle Third"] = stats["Actions to Reach Middle Third"] + 1
                    stats["Time to Reach Middle Third"] = round(float((current_time - start_time) / 24), 2)
                    stats["Lane to Enter Middle Third From"] = lane
                    stats["How was Middle Third Entered"] = e_type
                if stats["Reaches Final Third"] == False:
                    stats["Actions to Reach Final Third"] = stats["Actions to Reach Final Third"] + 1
            elif current_third == "Final":
                if stats["Reaches Final Third"] == False: 
                    stats["Reaches Final Third"] = True
                    stats["Actions to Reach Final Third"] = stats["Actions to Reach Final Third"] + 1
                    stats["Time to Reach Final Third"] = round(float((current_time - start_time) / 24), 2)
                    stats["Lane to Enter Final Third From"] = lane
                    stats["How was Final Third Entered"] = e_type

                    if stats["Reaches Middle Third"] == False:
                        stats["Bypasses Middle Third"] = True
                        stats["Reaches Middle Third"] = True
                        stats["Actions to Reach Middle Third"] = stats["Actions to Reach Middle Third"] + 1
                        stats["Time to Reach Middle Third"] = round(float((current_time - start_time) / 24), 2)
                        stats["Lane to Enter Middle Third From"] = lane
                        stats["How was Middle Third Entered"] = e_type

                if is_in_attacking_box(point, is_attacking_right):
                    if stats["Reaches Box"] == False:
                        stats["Reaches Box"] = True
                        stats["Actions to Reach Box"] = stats["Actions to Reach Middle Third"] + 1
                        stats["Time to Reach Box"] = round(float((current_time - start_time) / 24), 2)
                        stats["Lane to Enter Box From"] = lane
                        stats["Lanes to Enter the Box"] = [get_lane((event["Start X"], event["Start Y"])), get_lane((event["End X"], event["End Y"]))]
                        stats["How Was the Box Entered"] = e_type
                        if event["Type"] == "POSSESSION":
                            stats["Who Entered the Box"].append(event["From"]) 
                        else:
                            stats["Who Entered the Box"].append(event["From"])
                            stats["Who Entered the Box"].append(event["To"]) 
                                
        elif event["Type"] in ["RECOVERY", "BALL LOST", "BALL OUT"]:
            last_controlled_point = point

    if stats["Reaches Middle Third"] == False:
        stats["Actions to Reach Middle Third"] = 0
    if stats["Reaches Final Third"] == False:
        stats["Actions to Reach Final Third"] = 0
    if stats["Reaches Box"] == False:
        stats["Actions to Reach Box"] = 0

    # Where does the sequence end
    if last_controlled_point is not None:
        if is_defensive_third(last_controlled_point, is_attacking_right):
            stats["Ending Third"] = "Defensive"
        elif is_middle_third(last_controlled_point, is_attacking_right):
            stats["Ending Third"] = "Middle"
        elif is_final_third(last_controlled_point, is_attacking_right):
            stats["Ending Third"] = "Final"

    # Was there a goal
    final_event = events.iloc[-1]
    if final_event["Type"] == "SHOT":
        stats["Ended in a Shot"] = True
        if "GOAL" in final_event["Subtype"]:
            stats["Ended in a Goal"] = True

    return stats

def get_sequence(match, frame):
    for sequence in match.sequences:
        if sequence["StartFrame"] is None or sequence["EndFrame"] is None:
            continue

        start = sequence["StartFrame"]
        end = sequence["EndFrame"]

        if frame >= start and frame <= end:
            return sequence

    return None
