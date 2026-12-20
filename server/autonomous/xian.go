package autonomous

import (
	"strings"

	"github.com/robfig/cron/v3"

	"github.com/crestalnetwork/intentkit/server/models"
	"github.com/crestalnetwork/intentkit/server/wallets"
)

func (in TaskInput) schedule() (*cron.SpecSchedule, error) {
	if !in.XianEvent.Valid {
		return ParseCron(in.Cron)
	}
	if in.Cron != "" || in.TargetAgentID == "" {
		return nil, invalid("A Xian event needs a target agent and no cron schedule.")
	}
	return nil, validateXianEvent(in.XianEvent.Data)
}

func validateXianEvent(e models.XianEvent) error {
	if !wallets.IsXianNetwork(e.NetworkID) || !validField(e.Contract) || !validField(e.Event) {
		return invalid("A valid Xian network, contract and event are required.")
	}
	if e.CooldownSeconds < 0 || e.CooldownSeconds > 86400 {
		return invalid("Xian cooldown must be between 0 and 86400 seconds.")
	}
	if d := e.DexPriceChange; d != nil && !d.Valid() {
		return invalid("Invalid Xian DEX price filter.")
	}
	return validateXianFilters(e.Filters)
}

func validateXianFilters(fields map[string]string) error {
	if len(fields) > 3 {
		return invalid("Xian events support at most three indexed filters.")
	}
	for key, value := range fields {
		if !validField(key) || len(value) > 1024 {
			return invalid("Invalid indexed event name or value.")
		}
	}
	return nil
}

func validField(v string) bool { return strings.TrimSpace(v) != "" && len([]rune(v)) <= 128 }
