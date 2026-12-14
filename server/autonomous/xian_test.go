package autonomous

import (
	"encoding/json"
	"testing"
	"time"

	"github.com/stretchr/testify/require"
)

func TestXianEventClaim(t *testing.T) {
	f := newFixture(t)
	ctx := t.Context()
	var in TaskInput
	require.NoError(t, json.Unmarshal([]byte(`{"target_agent_id":"a1","prompt":"Describe","xian_event":{"contract":"currency","event":"Transfer","network_id":"xian-localnet"}}`), &in))
	task := f.add(t, in)
	require.Nil(t, task.NextRunTime)
	s := f.scheduler()
	claim := func() []claimedRun {
		runs, err := s.claimDue(ctx, time.Now(), 10)
		require.NoError(t, err)
		return runs
	}
	require.Empty(t, claim())
	require.NoError(t, f.db.Exec("UPDATE autonomous_tasks SET xian_pending_prompt='Transfer 123' WHERE id=?", task.ID).Error)
	_, err := Update(ctx, f.env, "t1", task.ID, TaskPatch{Name: new("Renamed"), Prompt: &in.Prompt, TargetAgentID: &in.TargetAgentID})
	require.NoError(t, err)
	runs := claim()
	require.Len(t, runs, 1)
	require.Equal(t, "xian_event", runs[0].exec.Trigger)
	require.Equal(t, "Transfer 123", runs[0].task.Prompt)
	require.Equal(t, "Describe", f.task(t, task.ID).Prompt)
	require.Empty(t, claim())
	in.Cron = "* * * * *"
	_, err = Add(ctx, f.env, "t1", "u1", in)
	require.Error(t, err)
}
