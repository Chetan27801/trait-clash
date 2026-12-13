"""Lua scripts. Redis runs each script atomically: no other command interleaves,
so "check then write" can't race with another node doing the same.

Key layout (one room):
    tc:game:{room}        HASH  state=<GameState JSON>, version, phase, deadline, seed
    tc:game:{room}:seats  HASH  <user_id> -> 0 | 1
Both keys carry a TTL that every write refreshes, so abandoned rooms clean themselves up.
"""

# KEYS[1] = seats   ARGV[1] = user_id   ARGV[2] = ttl seconds
# Returns the user's seat (existing or newly assigned), or -1 if both seats are taken.
CLAIM_SEAT = """
local seat = redis.call('HGET', KEYS[1], ARGV[1])
if seat then
  redis.call('EXPIRE', KEYS[1], ARGV[2])
  return tonumber(seat)
end
local taken = redis.call('HLEN', KEYS[1])
if taken >= 2 then
  return -1
end
redis.call('HSET', KEYS[1], ARGV[1], taken)
redis.call('EXPIRE', KEYS[1], ARGV[2])
return taken
"""

# KEYS[1] = game   ARGV = state, version, phase, deadline, seed, ttl
# Creates the game only if none exists. Returns 1 if this call created it, else 0.
# Both joining nodes may race to start the game; exactly one wins.
CREATE_GAME = """
if redis.call('HEXISTS', KEYS[1], 'version') == 1 then
  return 0
end
redis.call('HSET', KEYS[1], 'state', ARGV[1], 'version', ARGV[2], 'phase', ARGV[3],
           'deadline', ARGV[4], 'seed', ARGV[5])
redis.call('EXPIRE', KEYS[1], ARGV[6])
return 1
"""

# KEYS[1] = game, KEYS[2] = seats
# ARGV = expected_version, state, new_version, phase, deadline, ttl
# Optimistic concurrency: write only if nobody changed the game since we read it.
# Returns 1 on success, 0 if the version moved on (caller re-reads and retries).
COMPARE_AND_SET = """
if redis.call('HGET', KEYS[1], 'version') ~= ARGV[1] then
  return 0
end
redis.call('HSET', KEYS[1], 'state', ARGV[2], 'version', ARGV[3], 'phase', ARGV[4],
           'deadline', ARGV[5])
redis.call('EXPIRE', KEYS[1], ARGV[6])
redis.call('EXPIRE', KEYS[2], ARGV[6])
return 1
"""
