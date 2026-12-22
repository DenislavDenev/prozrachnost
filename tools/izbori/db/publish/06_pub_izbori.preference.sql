SELECT election_code, lpad(rik, 2, '0'), party_id, candidate_no, candidate_name::text::pub.role_name, votes FROM izbori.preference
