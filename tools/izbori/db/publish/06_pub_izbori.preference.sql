SELECT election_code, rik, party_id, candidate_no, candidate_name::text::pub.role_name, votes FROM izbori.preference
