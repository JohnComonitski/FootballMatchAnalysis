import FootballMatchAnalysis.metrica.Metrica_IO as mio
import FootballMatchAnalysis.metrica.Metrica_Velocities as mvel
from FootballMatchAnalysis.objects.moment import Moment
from FootballMatchAnalysis.objects.player import Player
from FootballMatchAnalysis.objects.ball import Ball
from FootballMatchAnalysis.analysis.utils import *
import cv2
import pandas as pd

class Match:
    def __init__(self, DATADIR, game_id):
        self.datadir = DATADIR
        self.game_id = game_id
  
        # Data Prep and Processing
        events, metadata, raw_events = mio.read_event_data(DATADIR,game_id)
        tracking_home = mio.tracking_data(DATADIR,game_id, 'Home')
        tracking_away = mio.tracking_data(DATADIR,game_id, 'Away')

        self.metadata = metadata
        self.raw_events = raw_events
        
        self.league_id = None
        if metadata and "league_id" in metadata:
            self.league_id = metadata["league_id"]

        self.year = None
        if metadata and "league_id" in metadata:
            self.year = metadata["year"]

        if tracking_home is not None:
            tracking_home = mio.to_metric_coordinates(tracking_home)
        if tracking_away is not None:
            tracking_away = mio.to_metric_coordinates(tracking_away)

        tracking_home,tracking_away = mio.to_single_playing_direction(tracking_home,tracking_away)
        
        # Calculate Player Velocities
        if tracking_home is not None:
            tracking_home = mvel.calc_player_velocities(tracking_home,smoothing=True)
        if tracking_away is not None:
            tracking_away = mvel.calc_player_velocities(tracking_away,smoothing=True)

        self.events = events
        self.tracking_home = tracking_home
        self.tracking_away = tracking_away
        self.game_states = None
        self.time_on_ball = None
        self.get_time_on_ball()
        self.generate_sequences()

    def event_types(self):
        return self.events['Type'].unique()

    def subevent_types(self, event_type):
        return self.events[self.events['Type']==event_type]['Subtype'].unique()

    def get_events(self, event_type):
        return self.events[self.events['Type']==event_type]
    
    def get_subtype_events(self, subevent_type):
        return self.events[self.events['Subtype']==subevent_type]
    
    def goals(self):
        shots = self.events[self.events.Type=='SHOT']
        return shots[shots['Subtype'].str.contains('-GOAL')]
    
    def players(self, team = None):
        if self.tracking_home is not None:
            if team == "Home":
                team = self.tracking_home.iloc[0]
                return self.players_to_list(team)
            elif team == "Away":
                team = self.tracking_away.iloc[0]
                return self.players_to_list(team)
            else:
                home = self.tracking_home.iloc[0]
                away = self.tracking_away.iloc[0]
                return self.players_to_list(home) + self.players_to_list(away)
        else:
            player_names = []
            if team is not None:
                all_player_names = self.events["From"].dropna().unique().tolist()
                for player_name in all_player_names:
                    p = self.get_player(player_name)
                    if p.team == int(team):
                        player_names.append(player_name)
            else:
                events = self.events    
                player_names = player_names + events["From"].dropna().unique().tolist()
            
            players = []
            for player_name in player_names:
                name = player_name.split("Player")[1]
                team = self.get_players_team(player_name)
                players.append(Player(None, None, None, None, None, team, name))

            return players

    def get_players_team(self, name):
        if "Player" not in name:
            name = f"Player{name}"
        
        events = self.events
        team = events.loc[events["From"] == name, "Team"].iloc[0]
        return team

    def get_event(self, frame, from_player=None, to_player=None):
        rows = self.events[self.events["Start Frame"] == frame]

        if rows.empty:
            return None

        if from_player is not None:
            if str(type(from_player)) == "<class 'FootballMatchAnalysis.objects.player.Player'>":
                from_player = f"Player{from_player.name}"
            rows = rows[rows["From"] == from_player]

        if to_player is not None:
            if str(type(to_player)) == "<class 'FootballMatchAnalysis.objects.player.Player'>":
                to_player = f"Player{to_player.name}"
            rows = rows[rows["From"] == to_player]

        if rows.empty:
            return None

        return rows.iloc[0]

    def get_moment(self, frame):
        time = round(int(frame) * 0.04, 2)
        state = self.current_state(time)

        events = self.events
        event = events[events["Start Frame"] == frame]

        if event.empty:
            event =  None
        else:
            event =  event.iloc[0]

        home = self.tracking_home
        home_players = None
        if home is not None:
            home_players = home[home["Time [s]"] == round(frame*0.04, 2)]
            if home_players.empty:
                home_players =  None
            else:
                home_players =  home_players.iloc[0]

        away = self.tracking_away
        away_players = None
        if away is not None:
            away_players = away[away["Time [s]"] == round(frame*0.04, 2)]
            if away_players.empty:
                away_players =  None
            else:
                away_players =  away_players.iloc[0]

        return Moment(frame, event, home_players, away_players, time, state)
    
    def home_team(self):
        return self.players(team=self.team_attacking_right())

    def away_team(self):
        return self.players(team=self.team_attacking_left())
    
    def ball(self):
        return Ball(None, None, None, None, None)

    def path(self, obj, start_frame=None, end_frame=None):
        if start_frame is None:
            start_frame = 1
        if end_frame is None:
            end_frame = len(self.tracking_home)

        x_col = "ball_x"
        y_col = "ball_y"
        tracking = self.tracking_home
        if "player" in str(type(obj)):
            x_col = f"{obj.team}_{obj.name}_x"
            y_col = f"{obj.team}_{obj.name}_y"
            if obj.team == "Away":
                tracking = self.tracking_away
        
        path = []
        for i in range(start_frame, end_frame):
            frame = tracking.iloc[i]
            path.append((frame[x_col], frame[y_col]))
        return path
    
    def get_game_states(self):
        shots = self.get_subtype_events("ON TARGET-GOAL")

        current_state = "0-0"
        game_states = { "0-0" : { "start" : 0, "end" : None } }
        for i, shot in shots.iterrows():
            time = shot["End Time [s]"]
            team = shot["Team"]
            home_goals = int(current_state.split("-")[0])
            away_goals = int(current_state.split("-")[1])
            if team == "Home":
                home_goals += 1
            else:
                away_goals += 1
            new_state = f"{home_goals}-{away_goals}"

            game_states[current_state]["end"] = time
            game_states[new_state] = { "start" : time, "end" : None }
            current_state = new_state

        self.game_states = game_states

    def current_state(self, time):
        if self.game_states is None:
            self.get_game_states()
        
        for state in self.game_states:
            if time >= self.game_states[state]["start"]:
                if self.game_states[state]["end"] is None:
                    return state
                
                if time <= self.game_states[state]["end"]:
                    return state

    def get_possessions(self):
        has_moment = True
        frame = 1
        while has_moment:
            moment = self.get_moment(frame)
            if moment is None:
                has_moment = False

    def get_time_on_ball(self, start=None, end=None, return_res=None):
        possessions_to_watch = []
        skip_events = [ "CHALLENGE", "CARD", "FAULT RECEIVED" ]
        if start is None:
            start = 0

        possessions = []
        last_possession = {
            "StartFrame" : None,
            "EndFrame" : None,
            "Team" : None,
            "Player" : None,
            "Period" : None
        }
        current_possession = {
            "StartFrame" : None,
            "EndFrame" : None,
            "Team" : None,
            "Player" : None,
            "Period" : None
        }

        
        events = self.events
        if start and end:
            events = self.events.loc[start:end]
            event = events.loc[start]
            current_possession["Team"] = event["Team"]
            current_possession["Player"] = event["From"]
            current_possession["StartFrame"] = event["Start Frame"]
            current_possession["Period"] = event["Period"]
        else:
            event = events.loc[1]
            current_possession["Team"] = event["Team"]
            current_possession["Player"] = event["From"]
            current_possession["StartFrame"] = event["Start Frame"]
            current_possession["Period"] = event["Period"]

        for i, event in events.iterrows():
            if(len(possessions) in possessions_to_watch):
                print(f"Num Possession: {len(possessions)}")
                print(current_possession)
                print()
                print(i)
                print(event)
                print(event["Details"])

            if current_possession["StartFrame"] is None and ( event["Type"] not in skip_events ) and ( event["Type"] not in ["BALL LOST", "BALL OUT", "PASS"] ):
                if(len(possessions) in possessions_to_watch):
                    print("START NEW POSSESSION")
                current_possession["Team"] = event["Team"]
                current_possession["Player"] = event["From"]
                current_possession["StartFrame"] = event["Start Frame"]
                current_possession["Period"] = event["Period"]
            else:
                if current_possession["StartFrame"] is None and ( event["Type"] not in skip_events ) and ( event["Type"] not in ["BALL LOST", "BALL OUT"] ):
                    current_possession["Team"] = event["Team"]
                    current_possession["Player"] = event["From"]
                    current_possession["StartFrame"] = event["Start Frame"]
                    current_possession["Period"] = event["Period"] 

                if event["Type"] == "PASS":
                    #if i-1 in events.index:
                    #    last_event = events.loc[i-1]
                    #    if last_event["Type"] == "SET PIECE" or event["Subtype"] == "GOAL KICK":
                    #        current_possession["StartFrame"] = event["Start Frame"]
                    
                    #Possesion of pass giver
                    current_possession["Team"] = event["Team"]
                    current_possession["Player"] = event["From"]
                    current_possession["EndFrame"] = event["Start Frame"]
                    current_possession["Period"] = event["Period"]

                    last_possession = current_possession.copy()
                    if(len(possessions) in possessions_to_watch):
                        print("Add Possession")
                        print(last_possession)
                        print()
                    possessions.append(last_possession)
                    current_possession = {
                        "StartFrame" : None,
                        "EndFrame" : None,
                        "Team" : None,
                        "Player" : None,
                    }

                    #Possession of pass reciever
                    current_possession["Team"] = event["Team"]
                    current_possession["Player"] = event["To"]
                    current_possession["StartFrame"] = event["End Frame"]
                    current_possession["Period"] = event["Period"]

                elif event["Type"] == "BALL LOST":

                    if i-1 in events.index:
                        last_event = events.loc[i-1]
                        if event["Subtype"] == "END HALF":
                            #Half is Over
                            current_possession["EndFrame"] = event["Start Frame"]
                            last_possession = current_possession.copy()
                            if(len(possessions) in possessions_to_watch):
                                print("Add Possession")
                                print(last_possession)
                                print()
                            possessions.append(last_possession)

                            #Kick Start new ball sequence
                            current_possession = {
                                "StartFrame" : None,
                                "EndFrame" : None,
                                "Team" : None,
                                "Player" : None,
                                "Period" : None
                            }
                        elif last_event["Type"] == "SET PIECE":

                            current_possession["Team"] = event["Team"]
                            current_possession["Player"] = event["From"]
                            #current_possession["StartFrame"] = event["Start Frame"]
                            current_possession["Period"] = event["Period"]

                            current_possession["EndFrame"] = event["Start Frame"]
                            last_possession = current_possession.copy()
                            if(len(possessions) in possessions_to_watch):
                                print("Add Possession")
                                print(last_possession)
                                print()
                            possessions.append(last_possession)

                            current_possession = {
                                "StartFrame" : None,
                                "EndFrame" : None,
                                "Team" : None,
                                "Player" : None,
                                "Period" : None
                            }
                        elif(current_possession["Player"] == event["From"]):
                            current_possession["EndFrame"] = event["Start Frame"]
                            last_possession = current_possession.copy()
                            if(len(possessions) in possessions_to_watch):
                                print("Add Possession")
                                print(last_possession)
                                print()
                            possessions.append(last_possession)

                            current_possession = {
                                "StartFrame" : None,
                                "EndFrame" : None,
                                "Team" : None,
                                "Player" : None,
                                "Period" : None
                            }
                elif "FAULT" in event["Type"]:
                    if current_possession["StartFrame"] is not None:
                        current_possession["EndFrame"] = event["Start Frame"]
                        last_possession = current_possession.copy()
                        if(len(possessions) in possessions_to_watch):
                            print("Add Possession")
                            print(last_possession)
                            print()
                        possessions.append(last_possession)

                        current_possession = {
                            "StartFrame" : None,
                            "EndFrame" : None,
                            "Team" : None,
                            "Player" : None,
                            "Period" : None
                        }
                elif event["Type"] == "RECOVERY":
                    if i-1 in events.index:
                        last_event = events.loc[i-1]
                        if event["Subtype"] == "THEFT" or last_event["Type"] != "BALL LOST":
                            #End Possession
                            current_possession["EndFrame"] = event["Start Frame"]

                            last_possession = current_possession.copy()
                            if(len(possessions) in possessions_to_watch):
                                print("Add Possession")
                                print(last_possession)
                                print()
                            possessions.append(last_possession)
                    current_possession["Team"] = event["Team"]
                    current_possession["Player"] = event["From"]
                    current_possession["StartFrame"] = event["Start Frame"]
                    current_possession["Period"] = event["Period"]
                elif event["Type"] == "CHALLENGE":
                    pass
                elif event["Type"] == "SET PIECE":
                    pass
                elif event["Type"] == "CARD":
                    pass
                elif event["Type"] ==  "FAULT RECEIVED":
                    #End of Possession
                    current_possession["EndFrame"] = event["Start Frame"]
                    last_possession = current_possession.copy()
                    if(len(possessions) in possessions_to_watch):
                        print("Add Possession")
                        print(last_possession)
                        print()
                    possessions.append(last_possession)

                    #Kick Start new ball sequence
                    current_possession = {
                        "StartFrame" : None,
                        "EndFrame" : None,
                        "Team" : None,
                        "Player" : None,
                        "Period" : None
                    }
                elif event["Type"] == "BALL OUT":
                    if i-1 in events.index:
                        last_event = events.loc[i-1]
                        #Free kick went out
                        if last_event["Type"] == "SET PIECE":
                            current_possession["Team"] = event["Team"]
                            current_possession["Player"] = event["From"]
                            current_possession["StartFrame"] = event["Start Frame"]
                            current_possession["Period"] = event["Period"]

                    #End of Possession
                    current_possession["EndFrame"] = event["Start Frame"]
                    last_possession = current_possession.copy()
                    if(len(possessions) in possessions_to_watch):
                        print("Add Possession")
                        print(last_possession)
                        print()
                    possessions.append(last_possession)

                    #Kick Start new ball sequence
                    current_possession = {
                        "StartFrame" : None,
                        "EndFrame" : None,
                        "Team" : None,
                        "Player" : None,
                        "Period" : None
                    }
                elif event["Type"] == "SHOT":
                    #End of Possession
                    current_possession["EndFrame"] = event["Start Frame"]
                    last_possession = current_possession.copy()
                    if(len(possessions) in possessions_to_watch):
                        print("Add Possession")
                        print(last_possession)
                        print()
                    possessions.append(last_possession)
                    
                    #Kick Start new ball sequence
                    current_possession = {
                        "StartFrame" : None,
                        "EndFrame" : None,
                        "Team" : None,
                        "Player" : None,
                        "Period" : None
                    }

        idx = 0
        for possession in possessions:
            possessions[idx]["Index"] = idx
            idx +=1

        if return_res:
            return possessions
        
        self.time_on_ball = possessions
    
    def generate_sequences(self):
        possessions = self.time_on_ball
        team_on_ball = None
        period = 1
        idx = 0

        raw_sequences = []
        current_sequence = []
        for possession in possessions:
            if team_on_ball is None:
                period = possession["Period"]
                team_on_ball = possession["Team"]
                
            if possession["EndFrame"] is None or possession["StartFrame"] is None:
                idx+=1
                continue

            length = possession["EndFrame"] - possession["StartFrame"]
            if length > (20*24):
                raw_sequences.append(current_sequence)
                current_sequence = []
                team_on_ball = None
                idx+=1
                continue

            if period != possession["Period"]:
                raw_sequences.append(current_sequence)
                current_sequence = []
                team_on_ball = None
                idx+=1
                continue

            if possession["Team"] == team_on_ball:
                current_sequence.append(possession)
            else:
                if length < 24:
                    if ((idx+1) < len(self.time_on_ball)) and self.time_on_ball[idx+1]["Team"] == team_on_ball:
                        current_sequence.append(possession)
                    else:
                        raw_sequences.append(current_sequence)
                        current_sequence = [ possession ]
                        team_on_ball = possession["Team"]
                        period = possession["Period"]
                else:
                    raw_sequences.append(current_sequence)
                    current_sequence = [ possession ]
                    team_on_ball = possession["Team"]
                    period = possession["Period"]

            idx+=1

        raw_sequences.append(current_sequence)

        sequences = []
        for raw_sequence in raw_sequences:
            if(len(raw_sequence) > 0):
                sequence = {
                    "Team" : raw_sequence[0]["Team"],
                    "StartFrame" : raw_sequence[0]["StartFrame"],
                    "EndFrame" : raw_sequence[-1]["EndFrame"],
                    "Period" : raw_sequence[0]["Period"],
                    "Possessions" : raw_sequence
                }
                sequences.append(sequence)

        self.sequences = sequences

    def whos_on_ball(self, frame_number):
        for possession in self.time_on_ball:
            if str(frame_number) == str(possession["StartFrame"]) and str(frame_number) == str(possession["EndFrame"]):
                return possession
            elif str(frame_number) >= str(possession["StartFrame"]) and str(frame_number) <= str(possession["EndFrame"]):
                return possession
            
    def generate_video(self, start_frame, end_frame, output_video="video.mp4"):
        moment = self.get_moment(start_frame)
        first_frame = moment.plot_moment()
        img = first_frame.cv2_image()
        height, width, layers = img.shape

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        video = cv2.VideoWriter(output_video, fourcc, 24, (width, height))
        video.write(img)
        first_frame.close()

        for frame in range(start_frame+1, end_frame+1):
            moment = self.get_moment(frame)
            plot = moment.plot_moment()

            img = plot.cv2_image()
            video.write(img)
            plot.close()

        video.release()

    def get_event_index(self, event):
        matches = self.events.apply(lambda r: r.equals(event), axis=1)
        idx = self.events.index[matches]

        if len(idx) == 0:
            raise ValueError("Row not found in DataFrame")
        if len(idx) > 1:
            raise ValueError("Multiple matching rows found")

        return idx[0]
    
    def get_events_frame(self, frame):
        events = self.events
        return events[ ( events["Start Frame"] == frame ) | ( events["End Frame"] == frame ) ]

    def get_events_startframe(self, frame):
        events = self.events
        return events[ ( events["Start Frame"] == frame ) ]

    def get_events_endframe(self, frame):
        events = self.events
        return events[ ( events["End Frame"] == frame )]
     
    def players_to_list(self, team):
        x_columns = [c for c in team.keys() if c[-2:].lower()=='_x' and c!='ball_x'] # column header for player x positions
        x_columns.sort()

        home_away = "Home"
        if(str(team.keys()[2][0:4]) == "Away"):
                home_away = "Away"

        players = []
        for x_col in x_columns:
            name = x_col.split("_")[1]
            players.append(Player(None, None, None, None, None, home_away, name))
        return players
    
    def get_player(self, name):
        players = self.players()
        for player in players:
            if f"Player{player.name}" == name:
                return player
            
        return None

    def get_team(self, player):
        team_ids = self.teams()
        for team_id in team_ids:
            for tmp_player in self.players(team_id):
                if player.name == tmp_player.name:
                    return team_id
        
    def teams(self):
        return self.events["Team"].unique().tolist()

    def team_attacking_right(self):
        events = self.events
        team_ids = self.teams()

        for team_id in team_ids:
            shots = events[events["Type"] == "SHOT"]
            shots = shots[shots["Team"] == team_id]

            avg_x = pd.to_numeric(shots["Start X"], errors="coerce").mean()
            if avg_x >= 0:
                return team_id

        return None

    def team_attacking_left(self):
        events = self.events
        team_ids = self.teams()
        
        for team_id in team_ids:
            shots = events[events["Type"] == "SHOT"]
            shots = shots[shots["Team"] == team_id]

            avg_x = pd.to_numeric(shots["Start X"], errors="coerce").mean()
            if avg_x <= 0:
                return team_id
            
        return None

    def is_attacking_right(self, player):
        if player.team == self.team_attacking_right():
            return True
        return False

    def is_attacking_left(self, player):
        if player.team == self.team_attacking_left():
            return True
        return False
    
    def team_in_possession(self, frame_number):
        possessions = self.time_on_ball
        for possession in possessions:
            start = possession["StartFrame"]
            end = possession["EndFrame"]

            if start is None or end is None:
                continue

            if frame_number > start and frame_number <= end:
                return possession["Team"]
            
    def player_on_ball(self, frame_number):
        possessions = self.time_on_ball
        for possession in possessions:
            start = possession["StartFrame"]
            end = possession["EndFrame"]

            if start is None or end is None:
                continue

            if frame_number > start and frame_number <= end:
                return self.get_player(possession["Player"])
            
    def get_possession(self, frame_number):
        possessions = self.time_on_ball
        for possession in possessions:
            start = possession["StartFrame"]
            end = possession["EndFrame"]

            if start is None or end is None:
                continue

            if frame_number > start and frame_number <= end:
                return possession
            
    def events_from_possession(self, possession):
        start = possession["StartFrame"]
        end = possession["EndFrame"]
        events = self.events

        subset =  events[(((events["Start Frame"] >= start) | (events["End Frame"] >= start)) & ((events["Start Frame"] <= end) | (events["End Frame"] <= end)))]
        return subset

    def get_sequence_from_event(self, event):
        sequences = self.sequences
        team = event["Team"]

        sequence_candidates = []
        for sequence in sequences:
            event_time = event["Start Frame"]
            if event_time >= sequence["StartFrame"] and event_time <= sequence["EndFrame"]: 
                sequence_candidates.append(sequence)


        for sequence in sequence_candidates:
            if sequence["Team"] == team:
                return sequence
            
        return None

    def formation(self, team_id, minute=None):
        raw_data = self.raw_events
        formationMapping = raw_data["formationIdNameMappings"]

        team = None
        if str(raw_data["matchCentreData"]["home"]["teamId"]) == str(team_id):
            team = raw_data["matchCentreData"]["home"]

        if str(raw_data["matchCentreData"]["away"]["teamId"]) == str(team_id):
            team = raw_data["matchCentreData"]["away"]

        if team is None:
            return None
        
        if minute == None:
            minute = 1

        for formation in team["formations"]:
            if minute >= formation["startMinuteExpanded"] and minute <= formation["endMinuteExpanded"]:
                return formationMapping[str(formation["formationId"])]

    def get_player_position(self, player):
        raw_data = self.raw_events
        team = self.get_team(player)

        home_away = "home"
        if str(raw_data["matchCentreData"]["home"]["teamId"]) != str(team):
            home_away = "away"

        for raw_player in raw_data["matchCentreData"][home_away]["players"]:
            if str(player.name) == str(raw_player["playerId"]):
                if "position" in raw_player:
                    if raw_player["position"] == "FW":
                        return "Forward"
                    elif raw_player["position"] == "GK":
                        return "Goalkeeper"
                    elif raw_player["position"] == "DC":
                        return "Centerback"
                    elif raw_player["position"] == "AMC":
                        return "Attacking Central Midfielder"
                    elif raw_player["position"] == "MC":
                        return "Central Midfielder"
                    elif raw_player["position"] == "DML":
                        return "Defensive Left Midfielder"
                    elif raw_player["position"] == "DMR":
                        return "Defensive Right Midfielder"
                    elif raw_player["position"] == "DR":
                        return "Right Fullback"
                    elif raw_player["position"] == "LR":
                        return "Leff Fullback"
                    elif raw_player["position"] == "Sub":
                        return ""
                    else:
                        return raw_player["position"]
                else:
                    ""

