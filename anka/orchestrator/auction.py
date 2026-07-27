"""
Anka Orchestrator - Combinatorial VCG Task Auction for Heterogeneous Agent Teams
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple
from anka.orchestrator.registry import AgentCard

logger = logging.getLogger("anka.orchestrator.auction")


@dataclass
class Bid:
    agent_id: str
    capabilities_offered: Set[str]
    bid_value: float  # Value = confidence * match_score / estimated_cost
    estimated_cost: float


@dataclass
class AuctionResult:
    winning_team: List[str]
    payments: Dict[str, float]
    total_value: float


class VCGAuctionManager:
    """Combinatorial Vickrey-Clarke-Groves (VCG) Auction Manager for incentive-compatible agent team formation."""

    def assemble_team(
        self, required_capabilities: Set[str], candidate_bids: List[Bid]
    ) -> AuctionResult:
        """Execute VCG auction to select optimal team covering all required capabilities."""
        if not candidate_bids:
            return AuctionResult(winning_team=[], payments={}, total_value=0.0)

        # Solve Winner Determination Problem (WDP) - Greedy set cover approximation
        winning_team, total_val = self._solve_wdp(required_capabilities, candidate_bids)
        winning_agent_ids = [b.agent_id for b in winning_team]

        # Calculate VCG payments: Payment_i = V(optimal without i) - V(others with i)
        payments: Dict[str, float] = {}
        for winner in winning_team:
            bids_without_winner = [b for b in candidate_bids if b.agent_id != winner.agent_id]
            _, val_without_winner = self._solve_wdp(required_capabilities, bids_without_winner)
            
            val_others_with_winner = total_val - winner.bid_value
            vcg_payment = max(0.0, val_without_winner - val_others_with_winner)
            payments[winner.agent_id] = round(vcg_payment, 4)

        logger.info("VCG Auction completed: Winning Team = %s, Payments = %s", winning_agent_ids, payments)
        return AuctionResult(winning_team=winning_agent_ids, payments=payments, total_value=total_val)

    def _solve_wdp(
        self, required_caps: Set[str], bids: List[Bid]
    ) -> Tuple[List[Bid], float]:
        """Greedy approximation for combinatorial team selection."""
        uncovered = set(required_caps)
        selected_bids: List[Bid] = []
        total_value = 0.0

        available_bids = list(bids)

        while uncovered and available_bids:
            # Pick bid with maximum marginal value per capability
            best_bid = None
            best_marginal = -1.0

            for bid in available_bids:
                new_covered = bid.capabilities_offered.intersection(uncovered)
                if not new_covered:
                    continue
                marginal_val = bid.bid_value * len(new_covered)
                if marginal_val > best_marginal:
                    best_marginal = marginal_val
                    best_bid = bid

            if not best_bid:
                break

            selected_bids.append(best_bid)
            total_value += best_bid.bid_value
            uncovered -= best_bid.capabilities_offered
            available_bids.remove(best_bid)

        return selected_bids, total_value
